"""Lector de extractos Emirates NBD ("STATEMENT OF ACCOUNT FOR THE PERIOD OF ...").

PDF DIGITAL -> se lee con reglas (rápido, exacto, sin IA).
PDF ESCANEADO -> se pasa al lector con modelo local (enbd_ia.py). Se detecta solo.

Tabla: Date | Description | Debits | Credits | Balance
    BROUGHT FORWARD                                         951,269.77 Cr   (saldo inicial)
    22-01-2024 CREDIT CARD PAYMENT        36,713.95         914,555.82 Cr   (movimiento)
             189434XXXXXX4223                                               (continuación)
- El saldo lleva "Cr" (a favor) o "Dr" (en contra = negativo), a veces pegado al número.
- Filas "... FORWARD" / "CLOSING BALANCE": no son movimientos.

Si es retiro o depósito se deduce de cómo cambia el saldo (y si no hay saldo anterior,
de la columna en la que está el importe). Luego se comprueba todo con los saldos.
"""

import re
from decimal import Decimal

import pdfplumber

from . import enbd_ia
from .comun import TOLERANCIA, Extracto, Movimiento, leer_importe, limpiar
from .comun import abrir_pdf

NOMBRE = "Emirates NBD"

FECHA = r"\d{2}-\d{2}-\d{4}"
IMP = r"\d{1,3}(?:,\d{3})*\.\d{2}"
LADO = r"(?:\s*(?P<lado>[A-Za-z]{2}))?"  # Cr / Dr

RE_CABECERA = re.compile(r"Date\s+Description\s+Debits\b.*\bBalance", re.I)
RE_MOV = re.compile(rf"^\s*(?P<f>{FECHA})\s+(?P<desc>.*?)\s+(?P<imp>{IMP})\s+(?P<saldo>{IMP}){LADO}\s*$")
RE_ARRASTRE = re.compile(
    rf"^\s*(?:{FECHA}\s+)?(?P<desc>[A-Za-z ]*(?:FORWARD|OPENING\s+BALANCE|CLOSING\s+BALANCE)[A-Za-z ]*?)"
    rf"\s+(?P<saldo>{IMP}){LADO}\s*$", re.I)
RE_PAGINA = re.compile(r"^===== PÁGINA")
RE_SALDO_INICIAL = re.compile(r"BROUGHT|OPENING", re.I)
RE_SALDO_FINAL = re.compile(r"CLOSING", re.I)

# Las continuaciones del concepto van sangradas (~13 espacios); filas y pies, a ~4-9 o 25+.
SANGRIA_MIN, SANGRIA_MAX = 11, 20


def detectar(texto: str) -> bool:
    return enbd_ia.detectar(texto)


def _es_escaneado(ruta_pdf) -> bool:
    """Un PDF escaneado tiene en cada página una imagen que ocupa casi toda la hoja."""
    if ruta_pdf is None:
        return False
    with abrir_pdf(ruta_pdf) as pdf:
        pagina = pdf.pages[0]
        for img in pagina.images:
            ancho = img["x1"] - img["x0"]
            alto = img["bottom"] - img["top"]
            if ancho > 0.8 * pagina.width and alto > 0.8 * pagina.height:
                return True
    return False


def _saldo(numero: str, lado: str | None) -> Decimal:
    valor = leer_importe(numero)
    return -valor if (lado or "").lower() == "dr" else valor


def _sangria(linea: str) -> int:
    return len(linea) - len(linea.lstrip(" "))


def leer(lineas: list[str], ruta_pdf=None) -> Extracto:
    if _es_escaneado(ruta_pdf):
        print("    Scanned PDF: reading it with the local AI model (slower).")
        return enbd_ia.leer(lineas, ruta_pdf)

    ext = Extracto(banco=NOMBRE)
    en_tabla = False
    actual: Movimiento | None = None
    previo: Decimal | None = None
    col_debe = col_haber = None  # posición de las columnas, por si hace falta

    for n, linea in enumerate(lineas, start=1):
        if RE_PAGINA.match(linea):
            en_tabla, actual = False, None
            continue
        if RE_CABECERA.search(linea):
            en_tabla, actual = True, None
            col_debe = linea.find("Debits") + len("Debits")
            col_haber = linea.find("Credits") + len("Credits") if "Credits" in linea else None
            continue
        if not en_tabla:
            continue
        if not linea.strip():
            actual = None  # una línea en blanco cierra el concepto (después vienen pies de página)
            continue

        m = RE_ARRASTRE.match(linea)
        if m:
            saldo = _saldo(m["saldo"], m["lado"])
            if RE_SALDO_INICIAL.search(m["desc"]) and ext.saldo_inicial is None and not ext.movimientos:
                ext.saldo_inicial = previo = saldo
            elif RE_SALDO_FINAL.search(m["desc"]):
                ext.saldo_final = saldo
            actual = None
            continue

        m = RE_MOV.match(linea)
        if m:
            imp, saldo = leer_importe(m["imp"]), _saldo(m["saldo"], m["lado"])
            donde = f"Line {n}"
            if previo is not None and abs(previo + imp - saldo) <= TOLERANCIA:
                importe = imp
            elif previo is not None and abs(previo - imp - saldo) <= TOLERANCIA:
                importe = -imp
            else:
                # Sin saldo anterior fiable: se mira en qué columna está el importe
                fin = m.end("imp")
                if col_debe is not None and col_haber is not None:
                    importe = -imp if abs(fin - col_debe) < abs(fin - col_haber) else imp
                else:
                    importe = imp
                if previo is not None:
                    ext.avisos.append(f"{donde}: the amount {imp} does not explain the balance change "
                                      f"({previo} -> {saldo}).")
            actual = Movimiento(m["f"].replace("-", "/"), limpiar(m["desc"]), importe, saldo, donde)
            ext.movimientos.append(actual)
            previo = saldo
            continue

        if actual is not None and SANGRIA_MIN <= _sangria(linea) <= SANGRIA_MAX:
            actual.descripcion = limpiar(actual.descripcion + " " + linea)

    return ext
