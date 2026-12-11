"""Lector de extractos de TARJETA DE CRÉDITO de HSBC Hong Kong (Premier Credit Card, Visa...). Sin IA.

Estructura (cada página repite la cabecera; la primera trae además el resguardo de pago abajo):
    Account number                                   <- número de la tarjeta principal
    4500 1234 1234 1234
    Card type        Credit limit
    PREMIER CREDIT CARD HKD100,000.00
    Statement date Statement balance
      12 JAN 2021     HKD77,080.56                   <- "CR" detrás = saldo a favor del cliente
    Post date Trans date   Description of transaction     Amount (HKD)
              PREVIOUS BALANCE                               42,551.01
              4500 1234 1234 1234 NAME SURNAME 123-456789-001      <- tarjeta (titular): se ignora
    02JAN 02JAN PAYMENT BY AUTOPAY - THANK YOU               42,551.01CR
    28DEC 26DEC SOME SHOP        MADRID   ES EUR  22.43        190.80
              *EXCHANGE RATE: 8.50718                                 <- se ignora
              4500 1234 5678 9012 M NAME SURNAME                      <- tarjeta adicional: se ignora
              STATEMENT BALANCE                               77,080.56
- Fechas sin año (DDMON): el año sale de la fecha del extracto; un mes posterior al del extracto es
  del año anterior (diciembre en un extracto de enero). Se usa la fecha de anotación (Post date),
  la que cuenta para el saldo del extracto.
- Importe: el último número de la línea, en la moneda de la tarjeta (lo de "ES EUR 22.43" es el
  importe original en divisa y se queda en la descripción).
- Signo (formato de siempre, desde el punto de vista del cliente): los gastos son negativos y lo
  que lleva "CR" (pagos a la tarjeta, devoluciones) positivo. Los saldos igual: una deuda es
  negativa y un saldo "CR" positivo. Así: saldo anterior + movimientos = saldo del extracto.
"""

import re
from decimal import Decimal

from .comun import Extracto, Movimiento, leer_importe, limpiar

NOMBRE = "HSBC Hong Kong Credit Card"


MESES = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}

_IMP = r"[\d,]*\d\.\d{2}"
RE_MOV = re.compile(r"^\s*(?P<d1>\d{1,2})\s?(?P<m1>[A-Z]{3})\s+(?P<d2>\d{1,2})\s?(?P<m2>[A-Z]{3})\s+"
                    r"(?P<desc>.*?)\s+(?P<imp>" + _IMP + r")(?P<cr>\s?CR)?\s*$")
RE_FECHA_SALDO = re.compile(r"^\s*(?P<d>\d{1,2})\s+(?P<m>[A-Z]{3})\s+(?P<y>\d{4})\s+[A-Z]{0,3}\s?"
                            r"(?P<imp>" + _IMP + r")(?P<cr>\s?CR)?(?:\s|$)")
RE_ANTERIOR = re.compile(r"PREVIOUS\s+BALANCE\s+(?P<imp>" + _IMP + r")(?P<cr>\s?CR)?\s*$", re.I)
RE_FINAL = re.compile(r"^\s*STATEMENT\s+BALANCE\s+(?P<imp>" + _IMP + r")(?P<cr>\s?CR)?\s*$", re.I)
RE_TARJETA = re.compile(r"^\s*(\d{4}) (\d{4}) (\d{4}) (\d{4})\s+(?P<tipo>[A-Z][A-Z ]*[A-Z])\s*$")
RE_TIPO = re.compile(r"CARD|VISA|MASTER|PLATINUM|AMEX|UNIONPAY", re.I)     # no un nombre de titular
RE_FECHA = re.compile(r"^\s*.*?\b(?P<d>\d{1,2})\s+(?P<m>[A-Z]{3})\s+(?P<y>\d{4})\b")
RE_SUBLINEA = re.compile(r"^\s{12,}(?P<t>[A-Z][A-Z .&/'-]{2,})\s*$")   # "CASH ADVANCE FEE" bajo una operación
RE_TARJETA_SOLA = re.compile(r"Account number\b.*\n\s*.*?(\d{4}) (\d{4}) (\d{4}) (\d{4})\s*$", re.I | re.M)


def detectar(texto: str) -> bool:
    return ("HSBC" in texto.upper() and re.search(r"Description\s+of\s+transaction", texto, re.I) is not None
            and re.search(r"PREVIOUS\s+BALANCE", texto) is not None
            and re.search(r"STATEMENT\s+BALANCE", texto) is not None
            and re.search(r"credit\s+card", texto, re.I) is not None)


def _saldo(imp: str, cr) -> Decimal:
    """Saldo de la tarjeta visto por el cliente: deuda negativa, 'CR' (a favor) positivo."""
    valor = leer_importe(imp)
    return valor if cr else -valor


def leer(lineas: list[str], ruta_pdf=None):
    ext = Extracto(banco=NOMBRE)
    anio = mes_ext = None
    tarjeta = tipo = ""
    pagina = 0
    final_resumen = None

    for n, linea in enumerate(lineas):
        if anio is None and re.search(r"Statement\s+date", linea, re.I):
            # la fecha va en la línea siguiente; el saldo a veces al lado y a veces no se puede leer
            # (extractos de 2018: fuente sin texto, sale como '!"#/*,&&'): entonces vale STATEMENT BALANCE
            for sig in lineas[n + 1:n + 3]:
                m = RE_FECHA.match(sig)
                if m and m.group("m") in MESES:
                    anio, mes_ext = int(m.group("y")), MESES[m.group("m")]
                    ms = RE_FECHA_SALDO.match(sig)
                    if ms and ext.saldo_final is None:
                        ext.saldo_final = _saldo(ms.group("imp"), ms.group("cr"))
                    break
        m = RE_TARJETA.match(linea)
        if m and not tarjeta and RE_TIPO.search(m.group("tipo")):
            tarjeta, tipo = m.group(4), m.group("tipo").title().replace("Hsbc", "HSBC")
    if not tarjeta:
        m = RE_TARJETA_SOLA.search("\n".join(lineas))
        if m:
            tarjeta = m.group(4)
    ext.cuenta = f"{tipo or 'Credit Card'} {tarjeta}".strip()
    if anio is None:
        ext.avisos.append("Statement date (year) not found.")

    def fecha(d: str, mes_txt: str) -> str:
        mes = MESES.get(mes_txt)
        if mes is None or anio is None:
            return f"{int(d):02d}/{mes_txt}/????"
        y = anio - 1 if mes > mes_ext else anio
        return f"{int(d):02d}/{mes:02d}/{y}"

    ultimo = None                 # la operación de la línea anterior (para "CASH ADVANCE FEE")
    for n, linea in enumerate(lineas, start=1):
        if linea.startswith("====="):
            mp = re.search(r"(\d+)", linea)
            pagina = int(mp.group(1)) if mp else pagina + 1
            continue
        m = RE_ANTERIOR.search(linea)
        if m:
            if ext.saldo_inicial is None:
                ext.saldo_inicial = _saldo(m.group("imp"), m.group("cr"))
            continue
        m = RE_FINAL.match(linea)
        if m:
            final_resumen = _saldo(m.group("imp"), m.group("cr"))
            continue
        m = RE_MOV.match(linea)
        if not m or m.group("m1") not in MESES or m.group("m2") not in MESES:
            ms = RE_SUBLINEA.match(linea)
            if ms and ultimo is not None and not RE_TIPO.search(ms.group("t")):
                ultimo.descripcion = limpiar(f"{ultimo.descripcion} {ms.group('t')}")   # "CASH ADVANCE FEE"
            ultimo = None
            continue
        valor = leer_importe(m.group("imp"))
        importe = valor if m.group("cr") else -valor
        ultimo = Movimiento(fecha(m.group("d1"), m.group("m1")), limpiar(m.group("desc")),
                            importe, None, f"Page {pagina}, line {n}")
        ext.movimientos.append(ultimo)

    if final_resumen is not None:
        if ext.saldo_final is None:
            ext.saldo_final = final_resumen
        elif ext.saldo_final != final_resumen:
            ext.avisos.append(f"The statement balance on page 1 ({ext.saldo_final}) and the STATEMENT BALANCE "
                              f"line ({final_resumen}) are different.")
    if ext.saldo_inicial is None:
        ext.avisos.append("PREVIOUS BALANCE not found.")
    if ext.saldo_final is None:
        ext.avisos.append("Statement balance not found.")
    return [ext]
