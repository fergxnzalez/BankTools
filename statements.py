"""Bank statements (PDF, the bank's CSV, or an Excel with one sheet per account) -> CSV for the accounting program.
100 % local: no internet.

Used from the BankTools window. It can also run on its own:
    py statements.py            converts every PDF/CSV in the "input" folder into "output"

If a statement does not add up, no CSV is created for it: NAME_ERRORS.txt explains why.
"""

from __future__ import annotations

import csv
import io
import re
import shutil
import sys
from pathlib import Path

import pdfplumber

from bancos import BANCOS, BANCOS_CSV, BANCOS_EXCEL
from datetime import datetime

from bancos.comun import (Extracto, PasswordRequired, abrir_pdf, archivo_oculto, comprobar, escribir_csv,
                          texto_pagina, texto_pagina_info)

HERE = Path(__file__).resolve().parent
INPUT = HERE / "input"
OUTPUT = HERE / "output"
CACHE = HERE / "cache"
EXTENSIONS = (".pdf", ".csv", ".xls", ".xlsx")
EXCEL = (".xls", ".xlsx")


def extract_lines(pdf_path: Path, passwords=(), ocr_pages=None) -> list[str]:
    """ocr_pages (optional list): gets the numbers of the scanned pages read with the macOS OCR."""
    lines = []
    with abrir_pdf(pdf_path, passwords) as pdf:
        for n, page in enumerate(pdf.pages, start=1):
            lines.append(f"===== PÁGINA {n} =====")  # page marker used by the bank readers
            text, via_ocr = texto_pagina_info(page)
            if via_ocr and ocr_pages is not None:
                ocr_pages.append(n)
            lines.extend(text.splitlines())
    return lines


def read_bank_csv(path: Path) -> tuple[list[str], list[dict]]:
    """Reads a bank CSV, tolerating different encodings and separators."""
    data = path.read_bytes()
    text = data.decode("latin-1")
    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialect = csv.Sniffer().sniff(text[:5000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    rows = list(reader)
    return reader.fieldnames or [], rows


RE_ACCOUNT = re.compile(r"(?:Account|A/C|Acct)\.?\s*(?:Number|No\.?|#)?\s*[:.]?\s*([A-Z]{0,4}[\d][\d\- ]{5,}\d)",
                        re.I)


def guess_account(lines) -> str:
    """Account number written on the statement (for readers that do not return one)."""
    for line in lines[:150]:
        m = RE_ACCOUNT.search(line)
        if m:
            return " ".join(m.group(1).split())
    return ""


def bank_name(bank) -> str:
    """Bank name for files, the Library and the Banks tab ('X (custom)' readers are the same bank X;
    several readers of the same bank get one name, see account_names)."""
    import account_names
    return account_names.bank(str(bank.NOMBRE).removesuffix(" (custom)"))


NOT_RECOGNISED = "Bank / layout not recognised"
DOES_NOT_ADD_UP = "Does not add up"
OTHER_PROBLEM = "Could not be read"


def _problem(path, reason, details, log, bank="", account="", errors_file=None, tried=()):
    try:
        import bank_registry
        bank_registry.add_problem(path, reason, details, bank, account, errors_file, tried)
    except Exception:
        pass


def _without_time_deposits(bank, result, log=None, name=""):
    """HSBC time deposits (the "Time Deposits" section) are never converted (see account_names)."""
    import account_names
    statements = result if isinstance(result, list) else [result]
    kept = []
    for ext in statements:
        account = f"{ext.cuenta or ''} {getattr(ext, 'divisa', '') or ''}"
        if account_names.is_time_deposit(bank_name(bank), account):
            if log is not None:
                log(f"  [LEFT OUT] {name}: {ext.cuenta} (time deposits are not converted)")
            continue
        kept.append(ext)
    return kept if isinstance(result, list) or len(kept) != 1 else kept[0]


def _join_wio(statements, summary, log, name=""):
    """Wio: always the same 5 accounts (AED / USD / EUR Current, AED / USD Savings). Each account is
    renamed with the summary of the statement (account_names.wio_summary) and the savings accounts of
    one currency (the bank opens and closes them with new numbers) are joined in one. Each account is
    checked on its own first (its balances), then the joined one keeps the sum of their balances.
    An account that cannot be told (not in the summaries, no type / currency) keeps its name."""
    import account_names
    from dataclasses import replace
    groups: dict[str, list] = {}
    order = []
    for ext in statements:
        currency = getattr(ext, "divisa", "") or ""
        was = f"{ext.cuenta}{' ' + currency if currency else ''}" if ext.cuenta else ""
        target = account_names.wio_account(ext.cuenta, currency, summary)
        if target is None:
            if ext.cuenta:
                log(f"  [NOTE] {name}: Wio account {was} not found in Summary of Accounts / Summary of "
                    f"Savings: kept with its own name.")
            order.append(ext)
            continue
        if target not in groups:
            groups[target] = []
            order.append(target)
        groups[target].append((was, ext))
    joined = []
    for item in order:
        if not isinstance(item, str):
            joined.append(item)
            continue
        parts = groups[item]
        new = Extracto(banco=parts[0][1].banco, cuenta=item)
        new.divisa = ""
        new.wio_was = [was for was, _ in parts if was]
        if len(parts) == 1:
            ext = parts[0][1]
            new.movimientos, new.avisos = ext.movimientos, list(ext.avisos)
            new.saldo_inicial, new.saldo_final = ext.saldo_inicial, ext.saldo_final
            new.total_retiros, new.total_ingresos = ext.total_retiros, ext.total_ingresos
            joined.append(new)
            continue
        openings, closings, rows = [], [], []
        for was, ext in parts:
            for problem in comprobar(ext) if (ext.movimientos or ext.avisos) else []:
                new.avisos.append(f"Account {was}: {problem}")
            opening, closing = _statement_balances(ext)
            if not ext.movimientos and opening is None:
                opening = closing
            if not ext.movimientos and closing is None:
                closing = opening
            openings.append(opening)
            closings.append(closing)
            rows += [replace(m, saldo=None, donde=f"{was}: {m.donde}" if was else m.donde)
                     for m in ext.movimientos]
        new.movimientos = sorted(rows, key=lambda m: _date_key(m.fecha))       # stable: same day keeps order
        new.saldo_inicial = sum(openings) if None not in openings else None
        new.saldo_final = sum(closings) if None not in closings else None
        log(f"  [JOINED] {name}: Wio {', '.join(new.wio_was)} -> {item}")
        joined.append(new)
    return joined


def _date_key(fecha):
    from datetime import datetime
    try:
        return datetime.strptime(fecha, "%d/%m/%Y")
    except ValueError:
        return datetime.max


def _failing_accounts(result) -> tuple[int, int]:
    """(accounts that would NOT get a CSV, accounts that would) - same rules as _save."""
    statements = result if isinstance(result, list) else [result]
    if not statements:
        return 1, 0
    bad = good = 0
    for ext in statements:
        if not ext.movimientos and not ext.avisos and (ext.saldo_inicial is None or ext.saldo_final is None
                                                        or ext.saldo_inicial == ext.saldo_final):
            continue
        if comprobar(ext):
            bad += 1
        else:
            good += 1
    return bad, good


def convert_file(path: Path, output: Path, log=print, passwords=(), collect=None, failed_accounts=None) -> bool:
    """collect (optional): dict to gather the accounts instead of writing one CSV per statement.
    Every reader that recognises the PDF is tried (readers created with Claude first): the first one
    whose result adds up is used. So a new reader for another layout of the same bank can never
    break the PDFs that already worked."""
    path = Path(path)
    try:
        if path.suffix.lower() == ".csv":
            header, rows = read_bank_csv(path)
            bank = next((b for b in BANCOS_CSV if b.detectar_csv(header)), None)
            if bank is None:
                log(f"  [ERROR] {path.name}: CSV format not recognised. A reader for it is needed.")
                _problem(path, NOT_RECOGNISED, "CSV format not recognised.", log)
                return False
            return _save(path, bank, bank.leer_csv(rows), output, log, collect=collect,
                         failed_accounts=failed_accounts, wio={})
        if path.suffix.lower() in EXCEL:
            from balances import read_excel
            sheets = read_excel(path)
            bank = next((b for b in BANCOS_EXCEL if b.detectar_excel(sheets, path)), None)
            if bank is None:
                log(f"  [ERROR] {path.name}: Excel layout not recognised. A reader for it is needed.")
                _problem(path, NOT_RECOGNISED, "Excel layout not recognised (only the HSBC Premier Excel with "
                                               "one sheet per account: fecha / concepto / debe / haber).", log)
                return False
            result = bank.leer_excel(sheets, path)
            for ext in result:
                for note in getattr(ext, "notas", []):
                    log(f"  [NOTE] {path.name}: {note}")
            return _save(path, bank, result, output, log, collect=collect, failed_accounts=failed_accounts)

        ocr_pages = []
        from bancos import ocr as ocr_mod
        ocr_mod.ultimo_error = ""
        try:
            lines = extract_lines(path, passwords, ocr_pages)
        except PasswordRequired as e:
            log(f"  [ERROR] {e} Add the PDF again and type its password when asked.")
            _problem(path, OTHER_PROBLEM, f"{e} Add the PDF again and type its password.", log)
            return False
        if ocr_pages:
            log(f"  [OCR] {path.name}: scanned page(s) {', '.join(map(str, ocr_pages))} read with the macOS OCR.")
        text = "\n".join(lines)
        if not any(l.strip() for l in lines if not l.startswith("=====")):
            from bancos import ocr
            hint = (f" OCR: {ocr.ultimo_error}" if ocr.ultimo_error else "") if sys.platform == "darwin" \
                else " Scanned PDFs are read (OCR) only on a Mac."
            log(f"  [ERROR] {path.name}: the PDF has no text (scanned image without OCR).{hint}")
            _problem(path, OTHER_PROBLEM, f"The PDF has no text (scanned image without OCR).{hint}", log)
            return False
        if "HSBC" in text.upper():
            # HSBC "Time Deposits" section: removed before any reader sees it (3.0.3), also the
            # readers created with Claude, which put those deposits into the USD / EUR accounts
            from bancos import hsbc as _hsbc
            lines = _hsbc.sin_plazos(lines)
            text = "\n".join(lines)
        wio = None
        if re.search(r"\bWIO\b", text, re.I):
            # Wio: which numbers are current / savings accounts (3.0.8, see _join_wio)
            import account_names
            wio = account_names.wio_summary(lines)
        candidates = [b for b in BANCOS if b.detectar(text)]
        if not candidates:
            log(f"  [ERROR] {path.name}: bank not recognised. A reader for it is needed.")
            _problem(path, NOT_RECOGNISED, "No reader recognises this PDF: a reader is needed "
                                           "(Problems tab > Create / fix reader with Claude).", log)
            return False
        best, tried = None, []
        for bank in candidates:
            try:
                result = _without_time_deposits(bank, bank.leer(lines, path), log, path.name)
            except Exception as e:
                tried.append(f"{bank.NOMBRE}: {type(e).__name__}: {str(e)[:200]}")
                continue
            bad, good = _failing_accounts(result)
            tried.append(f"{bank.NOMBRE}: {'OK' if not bad else f'{bad} account(s) do not add up'}")
            if not bad:
                if len(tried) > 1:
                    log(f"  (used {bank.NOMBRE}; also tried: {'; '.join(tried[:-1])})")
                return _save(path, bank, result, output, log, account_hint=guess_account(lines), collect=collect,
                             failed_accounts=failed_accounts, tried=tried, wio=wio)
            if best is None or (bad, -good) < best[2]:     # fewest failing, then most correct accounts
                best = (bank, result, (bad, -good))
        if best is None:
            log(f"  [ERROR] {path.name}: {'; '.join(tried)}")
            _problem(path, OTHER_PROBLEM, "\n".join(tried), log, bank=bank_name(candidates[0]), tried=tried)
            return False
        return _save(path, best[0], best[1], output, log, account_hint=guess_account(lines), collect=collect,
                     failed_accounts=failed_accounts, tried=tried, wio=wio)
    except Exception as e:  # never stop the whole batch because of one file
        log(f"  [ERROR] {path.name}: unexpected problem: {type(e).__name__}: {e}")
        _problem(path, OTHER_PROBLEM, f"Unexpected problem: {type(e).__name__}: {e}", log)
        return False


def _save(path: Path, bank, result, output: Path, log, account_hint="", collect=None, failed_accounts=None,
          tried=(), wio=None) -> bool:
    """Checks every account and writes its CSV (or its error report).
    wio: for Wio files, the accounts of its summaries ({} for none): see _join_wio."""
    # Some banks (Citigold, Wio, Standard Chartered) have several accounts in one file -> one CSV each
    statements = result if isinstance(result, list) else [result]
    import account_names
    if statements and (wio or (wio is not None and account_names.is_wio(bank_name(bank)))):
        statements = _join_wio(statements, wio, log, path.name)
    if not statements:
        log(f"  [ERROR] {path.name} ({bank.NOMBRE}): no account found.")
        _problem(path, OTHER_PROBLEM, "No account found.", log, bank=bank_name(bank))
        return False
    problems = []

    all_ok = True
    for ext in statements:
        suffix = f"_{ext.cuenta}" if ext.cuenta else ""
        name = f"{path.stem}{suffix}"
        currency = getattr(ext, "divisa", "")
        account = f" {ext.cuenta}{' ' + currency if currency else ''}" if ext.cuenta else ""
        label = f"{path.name} ({bank.NOMBRE}{account})"

        if not ext.movimientos and not ext.avisos:
            same = (ext.saldo_inicial is None or ext.saldo_final is None
                    or ext.saldo_inicial == ext.saldo_final)
            if same:
                log(f"  [NO TRANSACTIONS] {label}: no CSV created.")
                continue

        errors = comprobar(ext)
        acc_name = (f"{ext.cuenta}{' ' + currency if currency else ''}" if ext.cuenta
                    else account_hint or "")
        import account_names
        acc_name = account_names.account(bank_name(bank), acc_name)
        if errors:
            _record(bank, acc_name, path, None, False)
            report = output / f"{name}_ERRORS.txt"
            extra = ["", "Readers tried: " + "; ".join(tried)] if len(tried) > 1 else []
            report.write_text("\n".join(errors + extra), encoding="utf-8")
            problems.append((acc_name, report, errors))
            if failed_accounts is not None and acc_name:
                failed_accounts.add((bank_name(bank), acc_name))
            log(f"  [DOES NOT ADD UP] {label}: {len(errors)} problem(s). "
                f"No CSV created. Details in {report.name}")
            all_ok = False
            continue

        stored = _to_library(bank, acc_name, ext.movimientos, path, log, *_statement_balances(ext),
                             replaces=getattr(ext, "wio_was", ()))
        account = stored or acc_name
        if collect is not None and account:
            collect.setdefault((bank_name(bank), account), []).append((path, ext))
            log(f"  [OK] {label}: {len(ext.movimientos)} transactions -> joined in the account file")
            continue
        target = output / f"{name}.csv"
        escribir_csv(ext, target)
        _record(bank, acc_name or "(single account)", path, target, True, ext.movimientos)
        net = sum(m.importe for m in ext.movimientos)
        balances = (f", balance {ext.saldo_inicial} -> {ext.saldo_final}"
                    if ext.saldo_inicial is not None else "")
        log(f"  [OK] {label}: {len(ext.movimientos)} transactions{balances}, "
            f"net {net:.2f}  ->  {target.name}")

    if all_ok:
        shutil.rmtree(CACHE / path.stem, ignore_errors=True)  # AI page cache no longer needed
        try:
            import bank_registry
            bank_registry.clear_problem(path)
        except Exception:
            pass
    else:
        details = "\n\n".join(f"Account {a or '(no number)'}:\n" + "\n".join(e[:20]) for a, _, e in problems)
        if len(tried) > 1:
            details += "\n\nReaders tried: " + "; ".join(tried)
        _problem(path, DOES_NOT_ADD_UP, details, log, bank=bank_name(bank),
                 account=problems[0][0] if problems else "", errors_file=problems[0][1] if problems else None,
                 tried=tried)
    return all_ok


def _statement_balances(ext) -> tuple:
    """(opening, closing) balances the statement shows (None if it shows none). Same rules as comprobar():
    without an opening balance, the balance of the first row minus its amount."""
    movements = ext.movimientos
    opening, closing = ext.saldo_inicial, ext.saldo_final
    if opening is None and movements and movements[0].saldo is not None:
        opening = movements[0].saldo - movements[0].importe
    if closing is None and movements and movements[-1].saldo is not None:
        closing = movements[-1].saldo
    return opening, closing


def _to_library(bank, account, movements, pdf, log, opening=None, closing=None, replaces=()) -> str:
    """Keeps the statement in the Library. Returns the account name used there ('' if not stored).
    replaces: other names this account of the statement was stored with before (they are removed)."""
    try:
        import library
        if not library.enabled():
            return ""
        new = library.add_statement(bank_name(bank), account, movements, Path(pdf), opening=opening,
                                    closing=closing, replaces=replaces)
        return new[0]["account"] if new else ""
    except Exception as e:  # the Library never stops a conversion
        log(f"  (not saved in the Library: {type(e).__name__}: {e})")
        return ""


def write_account_files(collect: dict, output: Path, log=print, failed_accounts=()) -> list[dict]:
    """One CSV per account with every statement of this conversion, sorted by date. If a statement
    of the same account failed, the file name ends in _INCOMPLETE (that statement is missing)."""
    from datetime import datetime
    written = []
    for (bank_label, account), parts in sorted(collect.items()):
        rows = []
        for pdf, ext in sorted(parts, key=lambda x: min(datetime.strptime(m.fecha, "%d/%m/%Y")
                                                         for m in x[1].movimientos)):
            for m in ext.movimientos:
                rows.append((datetime.strptime(m.fecha, "%d/%m/%Y"), m, Path(pdf)))
        rows.sort(key=lambda r: r[0])
        start, end = rows[0][0], rows[-1][0]
        period = f"{start:%Y-%m}" if f"{start:%Y-%m}" == f"{end:%Y-%m}" else f"{start:%Y-%m}_to_{end:%Y-%m}"
        clean = lambda s: " ".join(re.sub(r'[\\/:*?"<>|]+', " ", s).split())  # noqa: E731
        incomplete = (bank_label, account) in set(failed_accounts)
        target = output / f"{clean(bank_label)}_{clean(account)}_{period}{'_INCOMPLETE' if incomplete else ''}.csv"
        joined = Extracto(banco=bank_label, cuenta=account)
        joined.movimientos = [m for _, m, _ in rows]
        escribir_csv(joined, target)
        seen, repeated = {}, 0
        for _, m, pdf in rows:
            key = (m.fecha, m.descripcion, m.importe)
            if key in seen and seen[key] != pdf:
                repeated += 1
            seen.setdefault(key, pdf)
        try:
            import bank_registry
            bank_registry.record(bank_label, account, Path(rows[-1][2]).resolve(), target.resolve(), True,
                                 [m for _, m, _ in rows])
            bank_registry.remember_rows(target.resolve(), [(p.resolve(), _page_of(m.donde)) for _, m, p in rows])
        except Exception:
            pass
        note = f"  WARNING: {repeated} row(s) identical in two statements (same period twice?)" if repeated else ""
        if incomplete:
            note += "  WARNING: INCOMPLETE - a statement of this account did not add up (Problems tab)"
        log(f"  [ACCOUNT FILE] {target.name}: {len(rows)} transactions from {len(parts)} statement(s){note}")
        written.append({"bank": bank_label, "account": account, "file": target, "from": start.date(),
                        "to": end.date(), "incomplete": incomplete})
    return written


def complete_account_files(written: list[dict], output: Path, log=print) -> None:
    """An account file was _INCOMPLETE because a statement failed; that statement has now been
    converted: the complete file is rebuilt from the Library (whole period) and the old one removed."""
    try:
        import bank_registry
        import library
    except Exception:
        return
    data = bank_registry.load()
    files = data.setdefault("account_files", {})
    problems = bank_registry.problems()
    for w in written:
        key = f"{w['bank']}|{w['account']}"
        previous = files.get(key)
        start, end, old_file = w["from"], w["to"], None
        if previous and previous.get("incomplete") and not w["incomplete"]:
            still = any(p.get("bank") == w["bank"] and w["account"] in p.get("accounts", []) for p in problems)
            if not still and library.enabled():
                start = min(start, datetime.fromisoformat(previous["from"]).date())
                end = max(end, datetime.fromisoformat(previous["to"]).date())
                old_file = Path(previous["file"])
                chosen = [e for e in library.select({"bank": w["bank"], "account": w["account"]})
                          if (start.year, start.month) <= (e["year"], e["month"]) <= (end.year, end.month)]
                done = library.export(chosen, Path(output))
                if done:
                    for f in {old_file, Path(w["file"])} - {done[0]["file"]}:
                        f.unlink(missing_ok=True)
                    w["file"] = done[0]["file"]
                    log(f"  [ACCOUNT FILE COMPLETED] {done[0]['file'].name}: {done[0]['rows']} transactions "
                        f"({start:%m/%Y} - {end:%m/%Y}); the _INCOMPLETE file was removed.")
        files[key] = {"file": str(w["file"]), "from": start.isoformat(), "to": end.isoformat(),
                      "incomplete": w["incomplete"]}
    bank_registry.save(data)


def _page_of(donde):
    m = re.search(r"Page\s+(\d+)", str(donde or ""), re.I)
    return int(m.group(1)) if m else None


def _record(bank, account, pdf, csv, ok, movements=()):
    """Remembers the account for the Banks tab and the Viewer (never stops a conversion)."""
    try:
        import bank_registry
        bank_registry.record(bank.NOMBRE, account, Path(pdf).resolve(),
                             Path(csv).resolve() if csv else None, ok, movements)
    except Exception:
        pass


def convert(files, output: Path, log=print, passwords=(), failed=None, per_account=False,
            retry=False) -> tuple[int, int]:
    """Converts a list of files. Returns (correct, with problems).
    passwords: PDF passwords to try (kept in memory only).
    per_account: ONE CSV per account (all the statements of that account joined) instead of one per
    statement. Statements whose account number is unknown still get their own CSV."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    files = sorted(Path(f) for f in files if Path(f).suffix.lower() in EXTENSIONS and not archivo_oculto(f))
    if not files:
        log("No PDF, CSV or Excel files selected.")
        return 0, 0
    log(f"Processing {len(files)} file(s)...\n")
    ok = 0
    collect = {} if per_account else None
    failed_accounts: set = set()
    for f in files:
        log(f"{f.name}")
        good = convert_file(f, output, log, passwords, collect=collect, failed_accounts=failed_accounts)
        ok += good
        if not good and failed is not None:
            failed.append(f)
    if collect and retry:
        try:
            import bank_registry
            known = bank_registry.load().get("account_files", {})
        except Exception:
            known = {}
        for key in list(collect):
            info = known.get(f"{key[0]}|{key[1]}")
            if info and not info.get("incomplete"):
                log(f"  {key[0]} {key[1]}: already complete in {Path(info['file']).name} (kept in the Library)")
                del collect[key]
    if collect:
        log("\nOne CSV per account:")
        written = write_account_files(collect, output, log, failed_accounts)
        complete_account_files(written, output, log)
    log(f"\nFinished: {ok} correct, {len(files) - ok} with problems.")
    return ok, len(files) - ok


if __name__ == "__main__":
    INPUT.mkdir(exist_ok=True)
    convert([p for p in INPUT.iterdir()], OUTPUT)
