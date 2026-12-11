"""Lector de extractos ADCB ("Statement of Account").

Formato de la tabla:
    Date | Description | Chq/Ref No | Value Date | Debit | Credit | Balance
- Cada movimiento empieza con una fecha; el concepto puede seguir en las líneas de debajo.
- La cabecera se repite en cada página y cada página acaba con "Page N".
- Primera fila: saldo arrastrado (B/F) -> saldo inicial, no es un movimiento.
- Última fila: "CLOSING BALANCE" -> saldo final.
"""

import re

from .comun import Extracto, Movimiento, leer_importe, limpiar

NOMBRE = "ADCB"

FECHA = r"\d{2}/\d{2}/\d{4}"
IMP = r"-?[\d,]*\d\.\d{2}-?"

# Fila normal: fecha  concepto+ref  fecha_valor  debe  haber  saldo
RE_MOV = re.compile(
    rf"^\s*(?P<fecha>{FECHA})\s+(?:(?P<desc>.*?)\s+)?(?P<valor>{FECHA})\s+"
    rf"(?P<debe>{IMP})\s+(?P<haber>{IMP})\s+(?P<saldo>{IMP})\s*$"
)
# Por si alguna fila viene con la columna vacía en vez de 0.00: un solo importe + saldo
RE_MOV_UN_IMPORTE = re.compile(
    rf"^\s*(?P<fecha>{FECHA})\s+(?:(?P<desc>.*?)\s+)?(?P<valor>{FECHA})\s+"
    rf"(?P<imp>{IMP})\s+(?P<saldo>{IMP})\s*$"
)
RE_CIERRE = re.compile(
    rf"^\s*{FECHA}\s+CLOSING\s+BALANCE\s+(?:{FECHA}\s+)?(?P<saldo>{IMP})\s*$", re.I
)
RE_CABECERA = re.compile(
    r"Date\s+Description\s+.*Value\s+Date\s+Debit\s+Credit\s+Balance", re.I
)
RE_PIE = re.compile(r"^\s*Page\s+\d+\s*$", re.I)
RE_SALDO_INICIAL = re.compile(r"B/F|BROUGHT\s+FORWARD|OPENING\s+BALANCE", re.I)


def detectar(texto: str) -> bool:
    """¿Este PDF es un extracto de ADCB?"""
    return bool(RE_CABECERA.search(texto)) and (
        "Statement of Account" in texto or "ADCB" in texto.upper()
    )


def leer(lineas: list[str], ruta_pdf=None) -> Extracto:
    ext = Extracto(banco=NOMBRE)
    en_tabla = False
    actual: Movimiento | None = None

    for n, linea in enumerate(lineas, start=1):
        # Cambio de página o pie de página: se cierra la tabla hasta la siguiente cabecera
        if linea.startswith("=====") or RE_PIE.match(linea):
            en_tabla, actual = False, None
            continue
        if RE_CABECERA.search(linea):
            en_tabla, actual = True, None
            continue
        if not en_tabla or not linea.strip():
            continue

        m = RE_CIERRE.match(linea)
        if m:
            ext.saldo_final = leer_importe(m["saldo"])
            en_tabla, actual = False, None
            continue

        m = RE_MOV.match(linea)
        if m:
            desc = m["desc"] or ""
            debe, haber = leer_importe(m["debe"]), leer_importe(m["haber"])
            saldo = leer_importe(m["saldo"])
            es_primera = ext.saldo_inicial is None and not ext.movimientos
            if es_primera and (RE_SALDO_INICIAL.search(desc) or (debe == 0 and haber == 0)):
                ext.saldo_inicial = saldo
                actual = None
                continue
            actual = Movimiento(m["fecha"], limpiar(desc), haber - debe, saldo, f"Line {n}")
            ext.movimientos.append(actual)
            continue

        m = RE_MOV_UN_IMPORTE.match(linea)
        if m:
            # Sin columnas separadas: el signo sale de cómo cambia el saldo
            imp, saldo = abs(leer_importe(m["imp"])), leer_importe(m["saldo"])
            previo = ext.movimientos[-1].saldo if ext.movimientos else ext.saldo_inicial
            importe = imp if previo is None or saldo >= previo else -imp
            actual = Movimiento(m["fecha"], limpiar(m["desc"] or ""), importe, saldo, f"Line {n}")
            ext.movimientos.append(actual)
            continue

        # Línea de continuación del concepto del movimiento anterior
        if actual is not None:
            actual.descripcion = limpiar(actual.descripcion + " " + linea)

    return ext
