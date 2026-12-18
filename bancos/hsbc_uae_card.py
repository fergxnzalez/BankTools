"""Lector de extractos de TARJETA DE CRÉDITO de HSBC Emiratos (HSBC Bank Middle East: Emirates Skywards,
Premier, Cashback...). Reglas, sin IA. Texto digital o del OCR de macOS (bancos/ocr.py).

Estructura ("Details of your transactions this month"):
    Transaction                                  Original Amount  VAT  Total Amount
      Date  Posting Date Transaction Details                                (AED)
                    Opening Balance                                           0.00
                    1234 5678 9012 3456                          <- tarjeta (y titular en la línea siguiente)
                    JOHN SMITH
                    POS - (AP-123)-LA BOTIGA DEL PA  EUR 4.00   17.25   <- comercio, importe en divisa y en AED
     28-Jul-26 29-Jul-26 BARCELONA ES                            <- fechas (operación, anotación) + resto
                    EUR/AED 4.3125                               <- tipo de cambio (no se lee)
                    FOREIGN CURRENCY TRANSACTION FEE   0.34  0.02       <- comisión + IVA
                    CARD SCHEME FEE (AS PER VISA)      0.26  0.01   17.88   <- ... + TOTAL de la operación
                    -                                            <- separador entre operaciones
     11-Aug-26 11-Aug-26 ANNUAL FEE PRIMARY     1,500.00 75.00 1,575.00   <- operación en una línea
                    -
- Cada operación es un bloque entre separadores "-". Su importe es el TOTAL (último importe del
  bloque): compra + comisiones + IVA, que es lo que suma al saldo de la tarjeta.
- Fecha: la de anotación (Posting Date), la que cuenta para el saldo del extracto (como en HSBC HK).
- Signo (como en todas las tarjetas de BankTools, visto por el cliente): gastos negativos; pagos y
  devoluciones ("CR" o con "-") positivos. La deuda es un saldo negativo:
      saldo inicial (Opening Balance) + operaciones = - Total Outstanding on Statement Date.
"""

import re
from decimal import Decimal

from .comun import Extracto, Movimiento, leer_importe, limpiar

NOMBRE = "HSBC UAE Credit Card"

MESES = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}

DIVISAS = {"AED", "USD", "EUR", "GBP", "CHF", "JPY", "CNY", "AUD", "CAD", "BHD", "KWD", "OMR", "QAR", "SAR",
           "INR", "HKD", "SGD", "NZD", "SEK", "NOK", "DKK", "ZAR", "THB", "TRY", "EGP", "PKR", "PHP", "MYR",
           "IDR", "KRW", "TWD", "MXN", "BRL", "PLN", "CZK", "HUF", "RUB", "ILS", "JOD", "LKR", "MAD", "VND"}

# mes de 3 letras ("Sep") o 4 ("Sept", 3.1.5: HSBC escribe así septiembre)
_F = r"(?P<d{n}>\d{{1,2}})\s?-\s?(?P<m{n}>[A-Za-z0]{{3}}[A-Za-z]?)\s?-\s?(?P<y{n}>\d{{2}}(?:\d{{2}})?)"
RE_FECHAS = re.compile(r"^\s*" + _F.format(n=1) + r"\s+" + _F.format(n=2) + r"(?!\d)(?P<resto>.*)$")
RE_IMP = re.compile(r"(?<![\w.,/])-?\d{1,3}(?:,\d{3})*\.\d{2}(?:\s?(?:CR|DR))?-?(?![\w,]|\.\d)")
RE_CABECERA = re.compile(r"\bDate\b.*\bTransaction\s*Details\b", re.I)
RE_SEPARADOR = re.compile(r"^\s*[-–—_]\s*$")
RE_TARJETA = re.compile(r"^\s*(\d{4})[ -](\d{4})[ -](\d{4})[ -](\d{4})\s*$")
RE_TARJETA_P1 = re.compile(r"\b\d{4}-\d{4}-\d{4}-(\d{4})\b")
RE_CAMBIO = re.compile(r"\b[A-Z]{3}\s*/\s*[A-Z]{3}\b")               # EUR/AED 4.3125
RE_APERTURA = re.compile(r"Opening\s*Balance", re.I)
RE_CIERRE = re.compile(r"Closing\s*Balance", re.I)
RE_TITULO = re.compile(r"HSBC\s+(?P<tipo>[A-Za-z][\w &'.-]*?)\s+Credit\s*Card\s+Statement", re.I)
# "Total Outstanding on Statement Date (1) AED 7,277.26" (página 1)
RE_TOTAL_P1 = re.compile(r"Statement\s+Date\s*(?:\(\s*\w{1,2}\s*\))?\s*(?P<cur>[A-Z]{3})\s+(?P<imp>\d[\d,]*\.\d{2})"
                         r"(?P<cr>\s?CR)?", re.I)
RE_TOTAL_ACTUAL = re.compile(r"Total\s+\S+\s*\(\s*Current\s+Statement\s*\)", re.I)
RE_TOTAL_PREVIO = re.compile(r"Total\s+\S+\s*\(\s*Previous", re.I)
RE_SIN_MOVIMIENTOS = re.compile(r"^\s*NO\s+TRANSACTIONS\s*$", re.M)
RE_ARABE = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿‎‏]")


def detectar(texto: str) -> bool:
    return ("HSBC" in texto.upper() and re.search(r"Credit\s*Card\s+Statement", texto, re.I) is not None
            and RE_CABECERA.search(texto) is not None
            and (re.search(r"^\s*\d{1,2}-[A-Za-z]{3,4}-\d{2}\s+\d{1,2}-[A-Za-z]{3,4}-\d{2}\b", texto, re.M) is not None
                 or RE_SIN_MOVIMIENTOS.search(texto) is not None))   # 3.1.5: extracto sin operaciones


def _valor(tok: str) -> tuple[Decimal, bool]:
    """(importe sin signo, es abono): 'CR' o un '-' delante/detrás = abono (pago, devolución)."""
    t = tok.upper().replace(" ", "")
    abono = t.endswith("CR") or t.startswith("-") or t.endswith("-")
    t = t.removesuffix("CR").removesuffix("DR").strip("-")
    return leer_importe(t), abono


def _saldo(imp: str, cr) -> Decimal:
    """Saldo de la tarjeta visto por el cliente: deuda negativa, 'CR' (a favor) positivo."""
    valor = leer_importe(imp)
    return valor if cr else -valor


def _fecha(d: str, m: str, y: str) -> str | None:
    m = m.upper().replace("0", "O")
    if len(m) == 4 and m != "SEPT":
        return None
    mes = MESES.get(m[:3])
    if mes is None:
        return None
    anio = int(y) + (2000 if len(y) == 2 else 0)
    return f"{int(d):02d}/{mes:02d}/{anio}"


def _sin_importes(texto: str, primera: bool) -> str:
    """El texto de una línea sin los importes del final. En la primera línea del bloque se deja el
    importe en divisa ('EUR 4.00'): ayuda a reconocer la operación."""
    toks = list(RE_IMP.finditer(texto))
    if not toks:
        return texto
    corte = toks[0].start()
    # sólo los importes del final (los de en medio del texto, p.ej. una referencia, se quedan)
    for i in range(len(toks) - 1, 0, -1):
        if texto[toks[i - 1].end():toks[i].start()].strip():
            corte = toks[i].start()
            break
    base = texto[:corte].rstrip()
    fin = re.search(r"\b([A-Z]{3})$", base)
    if primera and fin and fin.group(1) in DIVISAS:
        base = f"{base} {toks[[t.start() for t in toks].index(corte)].group(0)}"
    return base


def leer(lineas: list[str], ruta_pdf=None):
    ext = Extracto(banco=NOMBRE)
    texto = "\n".join(lineas)

    # ------------------------------------------------------------ datos del extracto
    tarjeta = ""
    m = RE_TARJETA_P1.search(texto)
    if m:
        tarjeta = m.group(1)
    m = RE_TITULO.search(texto)
    tipo = limpiar(m.group("tipo")) if m else ""
    total_p1 = total_actual = previo = None
    m = RE_TOTAL_P1.search(texto)
    if m:
        total_p1 = _saldo(m.group("imp"), m.group("cr"))
        ext.divisa = m.group("cur").upper()
    for n, linea in enumerate(lineas):
        for rx, cual in ((RE_TOTAL_ACTUAL, "actual"), (RE_TOTAL_PREVIO, "previo")):
            if not rx.search(linea):
                continue
            for sig in lineas[n + 1:n + 8]:
                toks = RE_IMP.findall(RE_ARABE.sub(" ", sig))
                if toks:
                    v, abono = _valor(toks[-1] if cual == "actual" else toks[0])
                    valor = v if abono else -v
                    if cual == "actual" and total_actual is None:
                        total_actual = valor
                    elif cual == "previo" and previo is None:
                        previo = valor
                    break

    # ------------------------------------------------------------ la tabla de operaciones
    pagina = 0
    en_tabla = False
    saltar_titular = False
    bloque: list[tuple[str, int, int]] = []        # (texto, nº de línea, página)
    cierre_tabla = None

    def cerrar():
        nonlocal bloque
        b, bloque = bloque, []
        if not b:
            return
        fechas = [(i, RE_FECHAS.match(t)) for i, (t, _, _) in enumerate(b)]
        fechas = [(i, f) for i, f in fechas if f]
        importes = [(i, tok) for i, (t, _, _) in enumerate(b) if not RE_CAMBIO.search(t)
                    for tok in RE_IMP.findall(t)]
        donde = f"Page {b[0][2]}, line {b[0][1]}"
        if not fechas:
            if importes:
                ext.avisos.append(f"{donde}: amount without a transaction date (not read): "
                                  f"\"{limpiar(b[0][0])[:60]}\".")
            return                                  # texto suelto (publicidad, avisos)
        if len(fechas) > 1:
            ext.avisos.append(f"{donde}: several transactions without the '-' line between them: "
                              "they could not be separated.")
            return
        if not importes:
            ext.avisos.append(f"{donde}: transaction without amount.")
            return
        i_f, f = fechas[0]
        fecha = _fecha(f.group("d2"), f.group("m2"), f.group("y2")) or _fecha(f.group("d1"), f.group("m1"), f.group("y1"))
        if fecha is None:
            ext.avisos.append(f"{donde}: date not understood.")
            return
        valor, abono = _valor(importes[-1][1])
        partes = []
        for i, (t, _, _) in enumerate(b):
            if RE_CAMBIO.search(t):
                continue
            if i == i_f:
                t = f.group("resto")
            elif i > 0 and re.search(r"\bFEE\b|\bVAT\b", t, re.I) and RE_IMP.search(t):
                continue                            # líneas de comisión / IVA de una compra
            partes.append(_sin_importes(t, primera=(i == 0)))
        desc = limpiar(" ".join(partes)).strip(" -")
        ext.movimientos.append(Movimiento(fecha, desc, valor if abono else -valor, None,
                                          f"Page {b[i_f][2]}, line {b[i_f][1]}"))

    for n, bruta in enumerate(lineas, start=1):
        if bruta.startswith("====="):
            mp = re.search(r"(\d+)", bruta)
            pagina = int(mp.group(1)) if mp else pagina + 1
            en_tabla = False                       # en cada página la tabla empieza tras su cabecera
            continue
        linea = RE_ARABE.sub(" ", bruta).rstrip()
        if not en_tabla:
            if RE_CABECERA.search(linea):
                en_tabla = True
            continue
        if not linea.strip() or re.fullmatch(r"\s*\(?[A-Z]{3}\)?\s*", linea) or re.fullmatch(r"\s*Page\s*\d+\s*", linea, re.I):
            continue
        if RE_APERTURA.search(linea):
            toks = RE_IMP.findall(linea)
            if toks and ext.saldo_inicial is None:
                v, abono = _valor(toks[-1])
                ext.saldo_inicial = v if abono else -v
            continue
        if RE_CIERRE.search(linea):
            toks = RE_IMP.findall(linea)
            if toks:
                v, abono = _valor(toks[-1])
                cierre_tabla = v if abono else -v
            continue
        m = RE_TARJETA.match(linea)
        if m:
            cerrar()
            tarjeta = tarjeta or m.group(4)
            saltar_titular = True
            continue
        if saltar_titular:
            saltar_titular = False
            if not re.search(r"\d", linea):
                continue                           # nombre del titular
        if RE_SEPARADOR.match(linea):
            cerrar()
            continue
        bloque.append((linea, n, pagina))
    cerrar()

    # ------------------------------------------------------------ saldos
    ext.cuenta = limpiar(f"{tipo + ' ' if tipo else ''}Credit Card {tarjeta}")
    if ext.saldo_inicial is None:
        ext.saldo_inicial = previo
    finales = [v for v in (total_p1, total_actual, cierre_tabla) if v is not None]
    if finales:
        ext.saldo_final = finales[0]
        if any(v != finales[0] for v in finales[1:]):
            ext.avisos.append("The statement shows different closing balances (Total Outstanding on page 1 / "
                              "in the summary / Closing Balance).")
    if ext.saldo_inicial is None:
        ext.avisos.append("Opening Balance not found.")
    if ext.saldo_final is None:
        ext.avisos.append("Total Outstanding on Statement Date not found.")
    return [ext]
