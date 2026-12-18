"""Excel anonymizer: makes a copy of an .xls/.xlsx file that can be shared for support.

What is kept: sheets, rows, columns, cell types (number / date / text), number formats,
merged cells, bold, column widths. That is everything needed to write a reader for the file.

What is changed:
- Numbers: random, with the same number of digits, decimals and sign.
- Dates: same year and month, random day (always a valid date).
- Text: generic words (Date, Balance, Account, Debit, EUR...) are kept; any other word becomes
  XXXX (same length); digits inside text become random digits; dates inside text keep their format.
- The same original value always gives the same anonymized value (repeated accounts still match).
- Formulas are replaced by their last calculated value. Comments, document properties,
  hyperlinks and other hidden data are NOT copied.

The result is always an .xlsx file. 100 % local.
Bank statements can be anonymized too (to add a new bank reader):
  - PDF -> <name>_ANONYMOUS.txt: the text of every page with its layout (positions) and the
    "===== PÁGINA n =====" page markers the bank readers use, anonymized with the same rules.
  - bank CSV -> <name>_ANONYMOUS.csv: same separator, header row kept, other cells anonymized.
Usage:  py anonymize.py "file.xls" "statement.pdf" "bank.csv"   ->  ..._ANONYMOUS.* next to each
        (protected PDFs: add --password=THE_PASSWORD)
"""

from __future__ import annotations

import calendar
import datetime as dt
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXTRA_WORDS_FILE = HERE / "allowed_words.txt"  # optional: one extra allowed word per line

ALLOWED = set("""
date dates fecha fechas value valor day dia mes month year ano period periodo from to desde hasta
description descripcion concept concepto detail detalle details narrative particulars memo
reference ref referencia document documento doc number num no nr n numero id code codigo
amount importe amounts importes total totals subtotal sum suma
debit debits debe cargo cargos withdrawal withdrawals credit credits haber abono abonos deposit deposits
balance balances saldo saldos opening closing inicial final apertura cierre anterior previous
brought forward carried arrastre acumulado running
account accounts cuenta cuentas iban swift bic bank banks banco bancos entity entidad branch sucursal
currency currencies moneda monedas divisa divisas rate rates cambio tipo exchange fx
company empresa client cliente supplier proveedor customer type tipo category categoria
entry entries asiento asientos journal diario ledger mayor line linea lines lineas
transaction transactions movimiento movimientos operation operacion operaciones transfer transferencia
inward outward remittance payment pago pagos receipt cobro cobros fee fees comision comisiones
charge charges interest interes intereses tax iva vat card tarjeta cash efectivo cheque chq
status estado notes notas comments comentarios page pagina sheet hoja report informe statement extracto
group grupo subgroup level nivel parent padre name nombre user usuario created modified
yes no si true false n/a na
eur usd aed gbp chf jpy cny sar qar kwd bhd omr inr cad aud mxn
adcb enbd emirates nbd citi citigold citibank standard chartered scb wio
santander bbva caixabank sabadell bankinter kutxabank unicaja ibercaja abanca hsbc barclays
jan feb mar apr may jun jul aug sep sept oct nov dec january february march april june july august
september october november december ene abr ago dic enero febrero marzo abril mayo junio julio agosto
septiembre octubre noviembre diciembre mon tue wed thu fri sat sun
the and for with from into per via at on in of by as or not all any new old other others
statement statements available ledger cleared uncleared hold blocked overdraft limit narration
cheque cheques withdrawal withdrawals deposits credits debits summary sub savings current call fixed
term time salary purchase purchases pos atm online mobile internet direct standing order
refund reversal charges vat commission service services monthly annual quarterly
customer address branch telephone phone email fax website office officer manager relationship
local foreign own incoming outgoing internal external inter swift instant sepa
opening closing beginning ending end start total totals grand carried forward brought
priority personal business corporate premier gold platinum private banking wealth
debit credit cards visa mastercard amex number numbers code ref reference description particulars
page pages continued continuation contd cont generated printed issued date dates value
unit units price quantity qty units market
""".split())

RE_TOKEN = re.compile(r"[A-Za-zÀ-ÿ]+|\d+")
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
_MONTH_WORDS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "SEPT",
                "OCTOBER", "NOVEMBER", "DECEMBER"] + MONTHS
_MON = "(?:" + "|".join(sorted(_MONTH_WORDS, key=len, reverse=True)) + r")\.?(?![A-Za-z])"
RE_DAY_MONTH = re.compile(r"(?<![\d/.,-])(?P<d>\d{1,2})[ -](?=" + _MON + r")(?!\S+[ -]?\d{2,4}\b)", re.I)
# Boundaries inside glued words: "TransactionDetails" | "HKDSavings" -> HKD|Savings
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def kept_word(word: str, allowed) -> bool:
    """True if the anonymizer keeps this word as it is. PDFs without spaces glue words together
    ("TransactionDetails", "HKDSavings", "B/FBALANCE"): each piece counts as if it had spaces around
    it, so never more is kept than with spaces. (Also used by the check before sending to Claude.)"""
    if len(word) <= 2 or _strip_accents(word.lower()) in allowed:
        return True
    parts = _CAMEL.split(word)
    if len(parts) > 1:
        return all(kept_word(p, allowed) for p in parts)
    if word.isupper():                      # "FBALANCE" = "F" + "BALANCE"
        for cut in (1, 2):
            for longer in (word[cut:], word[:-cut]):
                if len(longer) >= 5 and _strip_accents(longer.lower()) in allowed:
                    return True
    return False


# Day glued to the month ('13DEC', '6Sep'), as in card statements and PDFs without spaces
RE_DAY_MONTH_GLUED = re.compile(r"(?<![\w/.,-])(?P<d>\d{1,2})(?=" + _MON + r")(?!\S+[ -]?\d{2,4}\b)", re.I)
RE_MONTH_DAY = re.compile(r"\b(?P<m>" + _MON + r")(?P<sep> )(?P<d>\d{1,2})\b(?![/.:\d])", re.I)
RE_DATE_TEXT = re.compile(r"\b(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})\b|\b(\d{4})([/.-])(\d{1,2})\6(\d{1,2})\b"
                          r"|\b(\d{1,2})([ -]?)(" + "|".join(MONTHS) + r")[A-Z]*\10(\d{4}|\d{2})\b", re.I)


def _strip_accents(text: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


class Anonymizer:
    def __init__(self, seed: int | None = None):
        self.rnd = random.Random(seed)
        self.memory: dict = {}
        self.allowed = set(ALLOWED)
        if EXTRA_WORDS_FILE.exists():
            for line in EXTRA_WORDS_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.strip() and not line.startswith("#"):
                    self.allowed.add(_strip_accents(line.strip().lower()))

    # ------------------------------------------------------------------ pieces
    def _digits(self, digits: str, keep_years: bool = False) -> str:
        if len(digits) >= 8:
            return "X" * len(digits)          # account / card numbers: hide completely
        if set(digits) == {"0"}:
            return digits                     # zero stays zero (0.00 shows an empty column)
        if keep_years and len(digits) == 4 and 1990 <= int(digits) <= 2099:
            return digits                     # a year on its own (Statement 2022, Jan2022)
        while True:  # never give back the original number
            out = [str(self.rnd.randint(0, 9)) for _ in digits]
            out[0] = "0" if digits[0] == "0" else str(self.rnd.randint(1, 9))  # keep leading zeros
            if "".join(out) != digits:
                return "".join(out)

    def _word(self, word: str) -> str:
        if kept_word(word, self.allowed):
            return word
        parts = _CAMEL.split(word)          # "MrJohnSmith" -> "Mr" + "Xxxx" + "Xxxxx"
        if len(parts) > 1:
            return "".join(self._word(p) for p in parts)
        return "".join("X" if c.isupper() else "x" for c in word)

    def _random_day(self, year: int, month: int) -> int:
        if not (1 <= month <= 12 and 1 <= year <= 9999):
            return self.rnd.randint(1, 28)
        return self.rnd.randint(1, calendar.monthrange(year, month)[1])

    def _text_date(self, m: re.Match) -> str:
        if m.group(9):  # 05NOV22, 05-Jan-2022, 5 January 2022: only the day changes
            day, year = m.group(9), m.group(12)
            y = int(year) + (2000 if len(year) == 2 else 0)
            new_day = self._random_day(y, MONTHS.index(m.group(11).upper()) + 1)
            return f"{new_day:0{len(day)}d}" + m.group(0)[len(day):]
        if m.group(1):  # dd/mm/yyyy
            day, sep, month, year = m.group(1), m.group(2), m.group(3), m.group(4)
            y = int(year) + (2000 if len(year) == 2 else 0)
            new_day = self._random_day(y, int(month))
            return f"{new_day:0{len(day)}d}{sep}{month}{sep}{year}"
        year, sep, month, day = m.group(5), m.group(6), m.group(7), m.group(8)
        new_day = self._random_day(int(year), int(month))
        return f"{year}{sep}{month}{sep}{new_day:0{len(day)}d}"

    # ------------------------------------------------------------------ values
    def text(self, value: str) -> str:
        key = ("t", value)
        if key not in self.memory:
            parts, last = [], 0
            for m in RE_DATE_TEXT.finditer(value):     # dates inside text keep their format
                parts.append(self._plain_text(value[last:m.start()]))
                parts.append(self._text_date(m))
                last = m.end()
            parts.append(self._plain_text(value[last:]))
            self.memory[key] = "".join(parts)
        return self.memory[key]

    def _plain_text(self, value: str) -> str:
        """Words -> X, digits -> random digits. A day next to a month name without year ('13 Dec',
        '13-DEC', '13DEC', 'Dec 13') becomes another VALID day (1-28), so it is still a real date (never '72 Dec')."""
        days = sorted([(m.start("d"), m.end("d")) for rx in (RE_DAY_MONTH, RE_DAY_MONTH_GLUED, RE_MONTH_DAY) for m in rx.finditer(value)])
        if days:
            out, last = [], 0
            for a, b in days:
                if a < last:
                    continue
                out.append(self._plain_part(value[last:a]))
                n = self.rnd.randint(1, 9) if b - a == 1 and not value[a] == "0" else self.rnd.randint(10, 28)
                out.append(f"{n:0{b - a}d}" if value[a] != "0" else f"0{self.rnd.randint(1, 9)}")   # same width
                last = b
            out.append(self._plain_part(value[last:]))
            return "".join(out)
        return self._plain_part(value)

    def _plain_part(self, value: str) -> str:
        def repl(m):
            tok = m.group(0)
            if not tok.isdigit():
                return self._word(tok)
            key = ("digits", tok)  # same number -> same fake number in the whole document
            if key not in self.memory:
                self.memory[key] = self._digits(tok, keep_years=True)
            return self.memory[key]
        # letters+digits glued together (e.g. FT2201234567) are handled piece by piece
        return RE_TOKEN.sub(repl, value)

    def number(self, value):
        key = ("n", type(value).__name__, value)
        if key not in self.memory:
            if isinstance(value, bool):
                new = value
            elif isinstance(value, int):
                s = str(abs(value))
                new = int(self._digits(s).replace("X", "9")) * (-1 if value < 0 else 1)
            else:
                s = repr(abs(value))
                if "e" in s or "inf" in s or "nan" in s:
                    new = value
                else:
                    ent, _, dec = s.partition(".")
                    dec = "" if dec == "0" else dec
                    ent_new = self._digits(ent).replace("X", "9")
                    dec_new = "".join(str(self.rnd.randint(0, 9)) for _ in dec)
                    new = float(f"{ent_new}.{dec_new or '0'}") * (-1 if value < 0 else 1)
            self.memory[key] = new
        return self.memory[key]

    def date(self, value):
        key = ("d", value)
        if key not in self.memory:
            if isinstance(value, dt.datetime):
                new = value.replace(day=self._random_day(value.year, value.month))
            elif isinstance(value, dt.date):
                new = value.replace(day=self._random_day(value.year, value.month))
            else:  # dt.time: keep
                new = value
            self.memory[key] = new
        return self.memory[key]

    def value(self, v):
        if v is None or v == "":
            return v
        if isinstance(v, (dt.datetime, dt.date, dt.time)):
            return self.date(v)
        if isinstance(v, (int, float)):
            return self.number(v)
        return self.text(str(v))


# ---------------------------------------------------------------------- reading
# Each sheet -> dict(name, hidden, cells={(row, col): (value, number_format, bold)},
#                    merged=[(r1, c1, r2, c2)], widths={col: width})  rows/cols start at 1

def _detect_format(path: Path) -> str:
    head = path.read_bytes()[:2048]
    if head.startswith(b"\xD0\xCF\x11\xE0"):
        return "xls"
    if head.startswith(b"PK"):
        return "xlsx"
    text = head.decode("utf-8", "ignore").lstrip("﻿ \r\n\t").lower()
    if "urn:schemas-microsoft-com:office:spreadsheet" in text or text.startswith("<?xml"):
        return "xml2003"
    if text.startswith("<"):
        return "html"
    return "text"


def _read_xlsx(path: Path) -> list[dict]:
    from openpyxl import load_workbook
    book = load_workbook(path, data_only=True)
    sheets = []
    for sh in book.worksheets:
        cells = {}
        for row in sh.iter_rows():
            for c in row:
                if c.value is None:
                    continue
                cells[(c.row, c.column)] = (c.value, c.number_format, bool(c.font and c.font.bold))
        widths = {}
        from openpyxl.utils import column_index_from_string
        for letter, dim in sh.column_dimensions.items():
            if dim.width:
                widths[column_index_from_string(letter)] = dim.width
        merged = [(m.min_row, m.min_col, m.max_row, m.max_col) for m in sh.merged_cells.ranges]
        sheets.append(dict(name=sh.title, hidden=sh.sheet_state != "visible",
                           cells=cells, merged=merged, widths=widths))
    return sheets


def _read_xls(path: Path) -> list[dict]:
    import xlrd
    try:
        book = xlrd.open_workbook(str(path), formatting_info=True)
        formatting = True
    except Exception:
        book = xlrd.open_workbook(str(path))
        formatting = False
    sheets = []
    for sh in book.sheets():
        cells = {}
        for r in range(sh.nrows):
            for c in range(sh.ncols):
                cell = sh.cell(r, c)
                if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    continue
                fmt, bold = "General", False
                if formatting:
                    xf = book.xf_list[cell.xf_index]
                    fmt_obj = book.format_map.get(xf.format_key)
                    fmt = fmt_obj.format_str if fmt_obj else "General"
                    bold = bool(book.font_list[xf.font_index].bold)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    try:
                        value = xlrd.xldate_as_datetime(cell.value, book.datemode)
                    except Exception:
                        value = cell.value
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    value = bool(cell.value)
                elif cell.ctype == xlrd.XL_CELL_ERROR:
                    value = xlrd.error_text_from_code.get(cell.value, "#ERROR")
                else:
                    value = cell.value
                cells[(r + 1, c + 1)] = (value, fmt, bold)
        merged = [(rlo + 1, clo + 1, rhi, chi) for rlo, rhi, clo, chi in sh.merged_cells] if formatting else []
        widths = {}
        if formatting:
            for c, info in sh.colinfo_map.items():
                widths[c + 1] = round(info.width / 256, 1)
        sheets.append(dict(name=sh.name, hidden=bool(getattr(sh, "visibility", 0)),
                           cells=cells, merged=merged, widths=widths))
    return sheets


def _read_markup(path: Path, kind: str) -> list[dict]:
    """'Excel' files that are really HTML tables or XML Spreadsheet 2003 (some programs export these)."""
    from html.parser import HTMLParser
    raw = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            pass

    class Tables(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.sheets, self.rows, self.row, self.cell, self.name = [], None, None, None, None

        def handle_starttag(self, tag, attrs):
            tag = tag.lower().split(":")[-1]
            attrs = {k.lower().split(":")[-1]: v for k, v in attrs}
            if tag in ("table", "worksheet"):
                if tag == "worksheet" or self.rows is None:
                    self.rows = []
                    self.name = attrs.get("name") or f"Sheet{len(self.sheets) + 1}"
                    self.sheets.append((self.name, self.rows))
            elif tag == "tr" or tag == "row":
                if self.rows is None:
                    self.rows = []
                    self.sheets.append((f"Sheet{len(self.sheets) + 1}", self.rows))
                self.row = []
                self.rows.append(self.row)
            elif tag in ("td", "th", "cell") and self.row is not None:
                index = attrs.get("index")
                if index and index.isdigit():
                    while len(self.row) < int(index) - 1:
                        self.row.append("")
                self.cell = []

        def handle_endtag(self, tag):
            tag = tag.lower().split(":")[-1]
            if tag in ("td", "th", "cell") and self.cell is not None and self.row is not None:
                self.row.append(" ".join("".join(self.cell).split()))
                self.cell = None
            elif tag == "table" and kind == "html":
                self.rows = None

        def handle_data(self, data):
            if self.cell is not None:
                self.cell.append(data)

    parser = Tables()
    parser.feed(text or "")
    sheets = []
    for name, rows in parser.sheets:
        cells = {(r, c): (v, "General", False)
                 for r, row in enumerate(rows, 1) for c, v in enumerate(row, 1) if v != ""}
        sheets.append(dict(name=name, hidden=False, cells=cells, merged=[], widths={}))
    return sheets


def read_any(path: Path) -> tuple[str, list[dict]]:
    kind = _detect_format(path)
    if kind == "xlsx":
        return kind, _read_xlsx(path)
    if kind == "xls":
        return kind, _read_xls(path)
    if kind in ("html", "xml2003"):
        return kind, _read_markup(path, kind)
    raise ValueError("This file is not a recognised Excel file (.xls / .xlsx).")


# ---------------------------------------------------------------------- writing

def anonymize_file(source, destination=None, seed=None) -> Path:
    source = Path(source)
    kind, sheets = read_any(source)
    anon = Anonymizer(seed)
    if destination is None:
        destination = source.with_name(anon.text(source.stem).replace(" ", "_") + "_ANONYMOUS.xlsx")
    destination = Path(destination)
    if destination.resolve() == source.resolve():
        raise ValueError("The anonymized file cannot overwrite the original.")

    from openpyxl import Workbook
    from openpyxl.styles import Font
    book = Workbook()
    book.remove(book.active)
    used = set()
    info = [["Original format", {"xls": "Excel 97-2003 (.xls, binary)", "xlsx": "Excel (.xlsx)",
                                 "html": "HTML table saved as Excel", "xml2003": "XML Spreadsheet 2003",
                                 }.get(kind, kind)],
            ["Original extension", source.suffix.lower()],
            ["Sheets", len(sheets)]]
    for i, s in enumerate(sheets, 1):
        name = anon.text(s["name"])[:31] or f"Sheet{i}"
        name = re.sub(r"[\[\]:*?/\\]", "_", name)
        while name in used:
            name = (name[:28] + f"_{i}")[:31]
        used.add(name)
        sh = book.create_sheet(name)
        if s["hidden"]:
            sh.sheet_state = "hidden"
        for (r, c), (value, fmt, bold) in s["cells"].items():
            cell = sh.cell(r, c, anon.value(value))
            if isinstance(cell.value, str):
                cell.data_type = "s"          # never turn text into a formula
            if fmt and fmt != "General":
                cell.number_format = fmt
            if bold:
                cell.font = Font(bold=True)
        for r1, c1, r2, c2 in s["merged"]:
            if r2 >= r1 and c2 >= c1 and (r2 > r1 or c2 > c1):
                sh.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)
        from openpyxl.utils import get_column_letter
        for c, w in s["widths"].items():
            sh.column_dimensions[get_column_letter(c)].width = w
        rows = max((r for r, _ in s["cells"]), default=0)
        cols = max((c for _, c in s["cells"]), default=0)
        info.append([f"Sheet {i}", f"{name}: {rows} rows x {cols} columns, {len(s['merged'])} merged ranges"
                                   f"{', hidden' if s['hidden'] else ''}"])
    sh = book.create_sheet("_ANONYMIZER_INFO")
    for row in info:
        sh.append(row)
    book.save(destination)
    return destination


# ---------------------------------------------------------------------- PDF and CSV statements

def _anonymous_name(anon: Anonymizer, source: Path, extension: str) -> Path:
    return source.with_name(anon.text(source.stem).replace(" ", "_") + "_ANONYMOUS" + extension)


def anonymize_pdf(source, destination=None, seed=None, passwords=()) -> Path:
    """PDF statement -> text with layout and page markers, anonymized.
    passwords: passwords to try if the PDF is protected (raises bancos.comun.PasswordRequired)."""
    try:
        import pdfplumber  # noqa: F401
    except ModuleNotFoundError:
        raise ValueError("PDF support is not installed (pdfplumber). See README: PDF support.")
    from bancos.comun import abrir_pdf, texto_pagina_info
    source = Path(source)
    anon = Anonymizer(seed)
    destination = Path(destination) if destination else _anonymous_name(anon, source, ".txt")
    lines, no_text, ocr = [], [], []
    from bancos import ocr as ocr_mod
    ocr_mod.ultimo_error = ""
    with abrir_pdf(source, passwords) as pdf:
        for n, page in enumerate(pdf.pages, start=1):
            text, via_ocr = texto_pagina_info(page)
            if via_ocr:
                ocr.append(n)
            if not text.strip():
                no_text.append(n)
            lines.append(f"===== PÁGINA {n} =====")
            lines.extend(anon.text(line) if line.strip() else line for line in text.splitlines())
        info = [f"# Anonymized with BankTools from a {len(pdf.pages)}-page PDF "
                f"(page size {round(pdf.pages[0].width)} x {round(pdf.pages[0].height)} pt)."
                if pdf.pages else "# Empty PDF."]
    if ocr:
        info.append(f"# Scanned pages read with the macOS OCR: {ocr}")
    if no_text:
        where = "the OCR could not read them" if sys.platform == "darwin" else "OCR only works on a Mac"
        info.append(f"# Pages without text (scanned images, {where}): {no_text}")
        from bancos import ocr
        if sys.platform == "darwin" and ocr.ultimo_error:
            info.append(f"# OCR error: {ocr.ultimo_error}")
    destination.write_text("\n".join(info + lines) + "\n", encoding="utf-8")
    return destination


def anonymize_csv(source, destination=None, seed=None) -> Path:
    """Bank CSV -> same CSV with the header kept and every other cell anonymized."""
    import csv
    import io
    source = Path(source)
    anon = Anonymizer(seed)
    destination = Path(destination) if destination else _anonymous_name(anon, source, ".csv")
    data = source.read_bytes()
    text = data.decode("latin-1")
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            pass
    try:
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    out = io.StringIO()
    writer = csv.writer(out, delimiter=dialect.delimiter, lineterminator="\r\n")
    for i, row in enumerate(rows):
        writer.writerow(row if i == 0 else [anon.text(c) if c.strip() else c for c in row])
    # newline="": the rows already end in \r\n; without it Windows writes \r\r\n (an empty line after each row)
    with open(destination, "w", encoding="utf-8", newline="") as f:
        f.write(out.getvalue())
    return destination


def anonymize_any(source, passwords=()) -> Path:
    """Chooses the right anonymizer by the file extension."""
    ext = Path(source).suffix.lower()
    if ext == ".pdf":
        return anonymize_pdf(source, passwords=passwords)
    if ext == ".csv":
        return anonymize_csv(source)
    if ext in (".xls", ".xlsx"):
        return anonymize_file(source)
    raise ValueError(f"{Path(source).name}: only .pdf, .csv, .xls and .xlsx files can be anonymized.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage: py anonymize.py "file.xls" "statement.pdf" "bank.csv"')
        sys.exit(1)
    args, passwords = [], []
    for arg in sys.argv[1:]:
        if arg.startswith("--password="):
            passwords.append(arg.split("=", 1)[1])
        else:
            args.append(arg)
    for arg in args:
        out = anonymize_any(arg, passwords)
        print(f"Created: {out}")
