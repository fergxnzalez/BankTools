"""Lector de extractos Standard Chartered PRIVATE BANK (Singapur), "Statement of Accounts" mensual.
Un PDF puede llevar varios meses seguidos (un extracto completo por mes). Reglas, sin IA.

De cada extracto solo interesa la sección "Cash Accounts Transactions":
    Date  Description       Value date   Debit   Credit   Account currency balance  Reference ... (%)
    SINGLE IB ACCOUNT - 0123456789 - USD                     <- cuenta y moneda
          Opening Balance                                6,784.29
    05 Jan 26 CREDIT INTEREST 16 Jan 26          0.02    6,784.31
    05 Feb 26 MATURED TIME DEPOSIT 02 Feb 26 4,457,000.00 4,463,784.31
          9% 17/11/2025-19/02/2026                           <- más descripción
          MM0123456789
                                                         6,784.31  6,784.31 0.02   <- saldo final (cuenta, ref., %)
          Closing Balance                                            0.00
- Cada fila: fecha, descripción, fecha valor, importe, saldo. El signo sale del saldo
  (saldo anterior +/- importe = saldo); si no cuadra de ninguna forma, de la columna (Debit/Credit).
- La tabla puede seguir en la página siguiente (se repite la cabecera).
- Cada mes repite la cuenta: se juntan todos los meses en un CSV por cuenta y moneda; el saldo de
  apertura de cada mes tiene que ser el de cierre del anterior.
- El PDF lleva la marca de agua "DUPLICATE" en letras sueltas: se ignoran (también si una letra
  queda pegada a un importe, p. ej. "C43,504.54").
"""

import re
from decimal import Decimal

from .comun import TOLERANCIA, Extracto, Movimiento, leer_importe, limpiar

NOMBRE = "Standard Chartered Private Bank"

MESES = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}
FECHA = r"\d{1,2}\s+[A-Za-z]{3}\s+\d{2}"
IMP = r"[A-Z]?-?[\d,]*\d\.\d{2}"
RE_CABECERA = re.compile(r"^\s*Date\s+Description\s+(?:Value\s+)?date\s+Debit\s+\S+\s+balance", re.I)
RE_CUENTA = re.compile(r"^\s*(?P<nombre>\S.*?\S)\s+-\s+(?P<div>[A-Z]{3})\s*$")
RE_APERTURA = re.compile(rf"^\s*Opening\b.*?\s(?P<imp>{IMP})\s*$", re.I)
RE_CIERRE = re.compile(r"^\s*Closing\b", re.I)
RE_FILA = re.compile(rf"^\s*(?P<fecha>{FECHA})\s+(?P<desc>.*?)\s+(?P<valor>{FECHA})\s+"
                     rf"(?P<importes>{IMP}(?:\s+{IMP})*)\s*$")
RE_RESUMEN = re.compile(rf"^\s*(?P<saldo>{IMP})\s+{IMP}\s+-?[\d.]+\s*$")   # saldo, saldo ref., %
RE_MARCA = re.compile(r"(?:(?<=\s{3})|^\s*)[A-Z](?=\s{3}|\s*$)")              # letra suelta de la marca de agua


def detectar(texto: str) -> bool:
    t = texto.upper()
    return ("STANDARD CHARTERED" in t and "PRIVATE BANK" in t
            and re.search(r"Date\s+Description\s+(?:Value\s+)?date\s+Debit", texto, re.I) is not None)


def _importe(tok: str) -> Decimal:
    return leer_importe(tok.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))


def _fecha(f: str) -> str:
    d, m, a = f.split()
    mes = MESES.get(m.upper())
    return f"{int(d):02d}/{mes:02d}/20{a}" if mes else f


def _sin_marca(linea: str) -> str:
    return RE_MARCA.sub(" ", linea).rstrip()


def leer(lineas: list[str], ruta_pdf=None):
    cuentas: dict[str, Extracto] = {}
    orden: list[str] = []
    ext = None             # cuenta de la tabla actual
    cols = None            # fin de las columnas Debit y Credit
    en_tabla = False
    ultimo = None
    pagina = 0

    for n, bruta in enumerate(lineas, start=1):
        if bruta.startswith("====="):
            mp = re.search(r"(\d+)", bruta)
            pagina = int(mp.group(1)) if mp else pagina + 1
            ultimo = None
            continue
        donde = f"Page {pagina}, line {n}"
        mh = RE_CABECERA.match(bruta)
        if mh:
            debit = re.search(r"Debit", bruta)
            credito = re.search(r"Debit\s+(\S+)", bruta)
            cols = (debit.end(), credito.end(1))
            en_tabla, ultimo = True, None
            continue
        if not en_tabla:
            continue
        linea = _sin_marca(bruta)
        if not linea.strip():
            if not bruta.strip():          # línea en blanco de verdad: se acaba la descripción
                ultimo = None
            continue                       # (una línea con solo la marca de agua no corta nada)
        if RE_CIERRE.match(linea):
            en_tabla, ext, ultimo = False, None, None
            continue
        mc = RE_CUENTA.match(linea)
        if mc and not re.search(r"\d\.\d{2}", linea):
            nombre = limpiar(mc.group("nombre"))
            partes = [p.strip() for p in nombre.split(" - ")]
            numero = partes[-1] if len(partes) > 1 else nombre
            clave = f"{numero}_{mc.group('div')}"
            if clave not in cuentas:
                cuentas[clave] = Extracto(banco=NOMBRE, cuenta=clave)
                orden.append(clave)
            ext, ultimo = cuentas[clave], None
            continue
        if ext is None:
            continue
        ma = RE_APERTURA.match(linea)
        if ma:
            saldo = _importe(ma.group("imp"))
            previo = ext.movimientos[-1].saldo if ext.movimientos else ext.saldo_final
            if ext.saldo_inicial is None and not ext.movimientos:
                ext.saldo_inicial = saldo
            elif previo is not None and abs(previo - saldo) > TOLERANCIA:
                ext.avisos.append(f"{donde}: opening balance {saldo} is not the previous closing "
                                  f"balance {previo} (a month is missing in the PDF?).")
            ext.saldo_final = saldo
            ultimo = None
            continue
        mf = RE_FILA.match(linea)
        if mf:
            toks = mf.group("importes").split()
            if len(toks) < 2:
                ext.avisos.append(f"{donde}: transaction without amount and balance.")
                ultimo = None
                continue
            importe, saldo = _importe(toks[-2]), _importe(toks[-1])
            previo = ext.movimientos[-1].saldo if ext.movimientos else ext.saldo_final
            if previo is not None and abs(previo + importe - saldo) <= TOLERANCIA:
                pass
            elif previo is not None and abs(previo - importe - saldo) <= TOLERANCIA:
                importe = -importe
            elif previo is not None:
                # no cuadra de ninguna forma: el saldo sube o baja (la comprobación de saldos avisará)
                importe = importe if saldo >= previo else -importe
            else:
                fin = linea.find(toks[-2], mf.start("importes")) + len(toks[-2])
                if abs(fin - cols[0]) < abs(fin - cols[1]):
                    importe = -importe
            ultimo = Movimiento(_fecha(mf.group("fecha")), limpiar(mf.group("desc")), importe, saldo, donde)
            ext.movimientos.append(ultimo)
            ext.saldo_final = saldo
            continue
        mr = RE_RESUMEN.match(linea)
        if mr:
            saldo = _importe(mr.group("saldo"))
            if ext.saldo_final is not None and abs(saldo - ext.saldo_final) > TOLERANCIA:
                ext.avisos.append(f"{donde}: closing balance {saldo} is not the last balance {ext.saldo_final}.")
            ultimo = None
            continue
        if ultimo is not None and not re.search(r"(?<![\d.])[\d,]*\d\.\d{2}(?![\d%])", linea):
            ultimo.descripcion = limpiar(ultimo.descripcion + " " + linea)

    resultado = [cuentas[c] for c in orden]
    if not resultado:
        e = Extracto(banco=NOMBRE)
        e.avisos.append("No 'Cash Accounts Transactions' found.")
        return [e]
    return resultado
