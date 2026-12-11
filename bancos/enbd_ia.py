"""Emirates NBD ESCANEADO: lectura con el modelo local (solo se usa si el PDF es una imagen).

Estos PDF vienen ESCANEADOS: su texto interno es un OCR de mala calidad (fechas e importes
con letras y espacios metidos), así que NO se lee el texto. Cada página con tabla se convierte
en imagen y la lee el modelo local Qwen3-VL (LM Studio, en este mismo ordenador).

Tabla: Date | Description | Debits | Credits | Balance (con "Cr"/"Dr" detrás del saldo).
- Primera fila de la página 1: saldo traído ("... FORWARD") -> saldo inicial.
- Filas "CARRIED/BROUGHT FORWARD" de cambio de página -> no son movimientos.

Seguridad: después se comprueba que los saldos cuadran fila a fila. Si una página no cuadra,
se vuelve a leer a más resolución. Si sigue sin cuadrar, NO se genera el CSV.
"""

import json
import re
from decimal import Decimal
from pathlib import Path

import pdfplumber

from .comun import Extracto, Movimiento, TOLERANCIA, leer_importe, limpiar
from .comun import abrir_pdf
from .ia_local import ErrorModelo, imagen_pagina, leer_tabla, modelo_disponible

NOMBRE = "Emirates NBD"

RE_CABECERA = re.compile(r"Date\s+Description\s+Debits\b.*\bBalance", re.I)  # tolerante: el OCR a veces rompe "Credits"
RE_SALDO_ARRASTRADO = re.compile(r"FORWARD|OPENING\s+BALANCE|CLOSING\s+BALANCE", re.I)
RE_PAGINA = re.compile(r"^===== PÁGINA (\d+) =====")
RESOLUCIONES = (150, 220)  # primer intento y reintento si la página no cuadra
# Las páginas ya leídas se guardan aquí (solo en este ordenador) para no repetirlas si el
# proceso se corta. Se borran solas cuando el CSV se genera bien.
CACHE = Path(__file__).resolve().parent.parent / "cache"

INSTRUCCIONES = """You read pages of a bank statement and return the transactions table as JSON.
Table columns: Date | Description | Debits | Credits | Balance.
Rules:
- Return EVERY row of the table, in order from top to bottom. Do not skip or invent rows.
- date: exactly as printed (DD-MM-YYYY). Empty string if the row has no date.
- description: all lines of the row's description joined with a single space, as printed.
- debit, credit, balance: copy the numbers exactly as printed (e.g. "1,234.56"). Use "" if the cell is empty.
- balance_side: "Cr" or "Dr" as printed after the balance, "" if none.
- Include rows like "BALANCE FORWARD" / "CARRIED FORWARD" / "BROUGHT FORWARD" as normal rows.
- Ignore Arabic text, page headers, footers, account details and legal text.
- Output compact JSON on a single line, without indentation."""

ESQUEMA = {
    "type": "object",
    "properties": {
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "date": {"type": "string"},
                    "description": {"type": "string"},
                    "debit": {"type": "string"},
                    "credit": {"type": "string"},
                    "balance": {"type": "string"},
                    "balance_side": {"type": "string", "enum": ["Cr", "Dr", ""]},
                },
                "required": ["date", "description", "debit", "credit", "balance", "balance_side"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["rows"],
    "additionalProperties": False,
}


def detectar(texto: str) -> bool:
    return bool(RE_CABECERA.search(texto)) and "STATEMENT OF ACCOUNT" in texto.upper()


def _paginas_con_tabla(lineas: list[str]) -> list[int]:
    """Páginas (1, 2, 3...) donde aparece la cabecera de la tabla. Las de texto legal se saltan."""
    paginas, actual = [], 0
    for linea in lineas:
        m = RE_PAGINA.match(linea)
        if m:
            actual = int(m.group(1))
        elif RE_CABECERA.search(linea) and actual not in paginas:
            paginas.append(actual)
    return paginas


def _importe(celda: str) -> Decimal:
    celda = re.sub(r"[^\d.,\-]", "", celda or "")
    return leer_importe(celda) if celda else Decimal("0")


def _saldo(celda: str, lado: str) -> Decimal:
    valor = abs(_importe(celda))
    es_deudor = lado == "Dr" or re.search(r"\bDr\b", celda or "", re.I)
    return -valor if es_deudor else valor


def _fecha(texto: str) -> str:
    return re.sub(r"[-.\s]+", "/", texto.strip())


def _convertir(filas: list[dict], pagina: int):
    """Pasa las filas del modelo a movimientos. Devuelve (saldo_inicial_de_la_pagina, movimientos)."""
    saldo_inicio, movs = None, []
    for i, f in enumerate(filas, start=1):
        desc = limpiar(f.get("description", ""))
        sin_importes = not (f.get("debit") or "").strip() and not (f.get("credit") or "").strip()
        if RE_SALDO_ARRASTRADO.search(desc) and sin_importes:
            if not movs and saldo_inicio is None and (f.get("balance") or "").strip():
                saldo_inicio = _saldo(f["balance"], f.get("balance_side", ""))
            continue  # fila de saldo arrastrado: no es un movimiento
        importe = _importe(f.get("credit")) - _importe(f.get("debit"))
        saldo = _saldo(f.get("balance"), f.get("balance_side", "")) if (f.get("balance") or "").strip() else None
        movs.append(Movimiento(_fecha(f.get("date", "")), desc, importe, saldo,
                               f"Page {pagina}, row {i}"))
    return saldo_inicio, movs


def _fallos(movs: list[Movimiento], previo: Decimal | None) -> int:
    """Cuántas filas no cuadran con el saldo anterior."""
    fallos = 0
    for m in movs:
        if m.saldo is None:
            fallos += 1
            previo = None
            continue
        if previo is not None and abs(previo + m.importe - m.saldo) > TOLERANCIA:
            fallos += 1
        previo = m.saldo
    return fallos


def _leer_pagina(modelo, pdf, n: int, ppp: int, carpeta: Path):
    """Lee una página con el modelo (o la recupera de la caché). None si falla dos veces."""
    archivo = carpeta / f"pagina_{n:03d}_{ppp}.json"
    if archivo.exists():
        return json.loads(archivo.read_text(encoding="utf-8"))
    for intento in (1, 2):
        try:
            filas = leer_tabla(modelo, imagen_pagina(pdf.pages[n - 1], ppp),
                               INSTRUCCIONES, ESQUEMA)["rows"]
            carpeta.mkdir(parents=True, exist_ok=True)
            archivo.write_text(json.dumps(filas, ensure_ascii=False), encoding="utf-8")
            return filas
        except ErrorModelo as e:
            print(f"      model error (attempt {intento}/2): {e}")
    return None


def leer(lineas: list[str], ruta_pdf) -> Extracto:
    ext = Extracto(banco=NOMBRE)
    modelo = modelo_disponible()
    paginas = _paginas_con_tabla(lineas)
    print(f"    Local model: {modelo} | {len(paginas)} pages with transactions")

    carpeta = CACHE / Path(ruta_pdf).stem
    fallidas = []
    previo = None
    with abrir_pdf(ruta_pdf) as pdf:
        for n in paginas:
            mejor = None
            for ppp in RESOLUCIONES:
                print(f"    Reading page {n} ({ppp} dpi)...", flush=True)
                filas = _leer_pagina(modelo, pdf, n, ppp, carpeta)
                if filas is None:
                    continue
                try:
                    inicio, movs = _convertir(filas, n)
                except (ValueError, KeyError) as e:
                    print(f"      invalid data on the page ({e})")
                    continue
                base = inicio if (inicio is not None and not ext.movimientos) else previo
                fallos = _fallos(movs, base)
                if mejor is None or fallos < mejor[0]:
                    mejor = (fallos, inicio, movs)
                if fallos == 0:
                    break
                print(f"      {fallos} row(s) do not match, reading again at higher resolution")
            if mejor is None:
                print(f"      ** page {n} could not be read, continuing with the others **")
                fallidas.append(n)
                previo = None
                continue
            _, inicio, movs = mejor
            if inicio is not None and ext.saldo_inicial is None and not ext.movimientos:
                ext.saldo_inicial = inicio
            ext.movimientos.extend(movs)
            if movs and movs[-1].saldo is not None:
                previo = movs[-1].saldo
    if fallidas:
        raise RuntimeError(
            f"pages {fallidas} could not be read. Run the conversion again: "
            f"the other pages are saved and only those pages will be repeated."
        )
    return ext
