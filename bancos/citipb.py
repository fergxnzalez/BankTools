"""Lector del "Transaction Report" de Citi Private Bank (PDF digital, apaisado). Reglas, sin IA.

Estructura (sección "Transaction Details - By Date", páginas con "Report Currency"):
    Trade  Value  Account  Transaction  Transaction  Description   Txn Ccy/  Units  Price  Amount  Market
    Date   Date   Number   Type         Number                     Exch Rate                       Value
  Cada movimiento ocupa 2-3 líneas:
    05Jan26 07Jan26 1/234567/890 FT Outgoing Swift FT2601234567 PAYEE NAME ...  EUR 0.98 (1,000.0000) EUR (1,000.00)
                        <continuación del tipo>   <continuación de la descripción>
             0/123456/789                                                        USD (1,080.00)   <- cuenta [+ valor USD]
  - El importe es el último número con 2 decimales de la 1.ª línea; negativo entre paréntesis.
    La moneda es la que va antes de los importes. Se comprueba que Units = Amount.
  - Las filas "Foreign Exchange" SIN importes son solo información del contrato de cambio:
    no son movimientos (las dos patas van en filas "Foreign Exchange - Buy/Sell").
  - NO hay saldos en este informe: no se puede comprobar saldo a saldo.
Salida: un CSV por cuenta y moneda (ARCHIVO_<cuenta>_<MONEDA>.csv).
"""

import re
from decimal import Decimal

from .comun import TOLERANCIA, Extracto, Movimiento, leer_importe, limpiar

NOMBRE = "Citi Private Bank"

MESES = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}
FECHA = r"\d{2}[A-Za-z]{3}\d{2}"
CUENTA = r"\d/\d{6}/\d{3}"
NUM = r"\(?-?[\d,]*\d\.\d+\)?"
NUM2 = r"\(?-?[\d,]*\d\.\d{2}\)?"          # importe con 2 decimales
RE_PRIMERA = re.compile(rf"^\s*(?P<fecha>{FECHA})\s+(?P<valor>{FECHA})\s+(?P<cuenta>{CUENTA})\s+(?P<resto>.*?)\s*$")
# Final de la 1.ª línea: MONEDA [cambio] unidades [MONEDA] importe
RE_IMPORTES = re.compile(rf"\s(?P<div>[A-Z]{{3}})(?:\s+(?P<cambio>\d+\.\d+))??\s+(?P<unidades>{NUM})"
                         rf"\s+(?:(?P<div2>[A-Z]{{3}})\s+)?(?P<importe>{NUM2})$")
RE_LINEA_CUENTA = re.compile(rf"^\s*(?P<cuenta>{CUENTA})(?:\s+(?P<div>[A-Z]{{3}})\s+(?P<mv>{NUM2}))?\s*$")
RE_NUM_TRANSACCION = re.compile(r"^[A-Z0-9][A-Z0-9-]{9,}$")
RE_CABECERA2 = re.compile(r"^\s*Date\s+Date\s+Number\s+(Type)\s+(Number)")

# Qué número de cuenta se usa para separar los CSV: el de la 1.ª línea ("primera") o el de la
# línea de abajo ("abajo"). Pendiente de confirmar con el PDF real.
CUENTA_DE = "abajo"
COMPROBAR_UNIDADES = True  # Units = Amount (se desactiva solo en pruebas con datos anonimizados)


def detectar(texto: str) -> bool:
    t = texto.upper()
    return "TRANSACTION REPORT" in t and "TRANSACTION DETAILS" in t and "CITI" in t


def _fecha(f: str) -> str:
    mes = MESES.get(f[2:5].upper())
    return f"{f[:2]}/{mes:02d}/20{f[5:]}" if mes else f


def _importe(texto: str) -> Decimal:
    t = texto.strip()
    negativo = t.startswith("(") and t.endswith(")")
    valor = leer_importe(t.strip("()"))
    return -valor if negativo else valor


def _separar_tipo(resto: str):
    """'FT Outgoing Swift FT2601234567 PAYEE ...' -> ('FT Outgoing Swift', 'PAYEE ...')"""
    palabras = resto.split()
    for i, p in enumerate(palabras):
        if i > 0 and RE_NUM_TRANSACCION.match(p):
            return " ".join(palabras[:i]), " ".join(palabras[i + 1:])
    return resto, ""


def leer(lineas: list[str], ruta_pdf=None) -> list[Extracto]:
    filas, actual, en_tabla, pagina, avisos = [], None, False, 0, []
    # Posiciones que dependen del documento (se calculan con la cabecera y las filas):
    columna_tipo = 30     # antes de esta columna, una línea de continuación lleva el TIPO
    margen = None         # sangría de las filas con fecha; el pie de página empieza igual de pegado

    def cerrar():
        nonlocal actual
        if actual is not None:
            filas.append(actual)
        actual = None

    for linea in lineas:
        if linea.startswith("===== PÁGINA"):
            cerrar()
            pagina += 1
            en_tabla = False
            continue
        cab = RE_CABECERA2.match(linea)
        if cab:
            en_tabla = True  # 2.ª línea de la cabecera de la tabla
            columna_tipo = (cab.start(1) + cab.start(2)) / 2
            continue
        if not en_tabla or not linea.strip():
            continue
        m = RE_PRIMERA.match(linea)
        sangria = len(linea) - len(linea.lstrip())
        if m and margen is None:
            margen = sangria
        if linea.strip().lower() == "continued" or (
                not m and sangria <= (margen if margen is not None else 2) + 2):
            cerrar()  # fin de la tabla en esta página: "continued" o texto pegado al margen (pie)
            en_tabla = False
            continue
        if m:
            cerrar()
            resto = m["resto"]
            imp = RE_IMPORTES.search(" " + resto)
            tipo, desc = _separar_tipo(resto[:imp.start() - 1].strip() if imp else resto)
            actual = {"pagina": pagina, "fecha": _fecha(m["fecha"]), "cuenta1": m["cuenta"],
                      "tipo": [tipo], "desc": [desc],
                      "imp": imp, "cuenta2": None, "texto": linea.strip()}
            continue
        if re.match(rf"^\s*{FECHA}\s", linea):
            avisos.append(f"Page {pagina}: line not understood: {linea.strip()[:80]}")
            continue
        if actual is None:
            avisos.append(f"Page {pagina}: line outside any transaction: {linea.strip()[:80]}")
            continue
        mc = RE_LINEA_CUENTA.match(linea)
        if mc:
            actual["cuenta2"] = mc["cuenta"]
            continue
        trozos = [t for t in re.split(r"\s{3,}", linea.strip()) if t]
        if sangria < columna_tipo and trozos:
            actual["tipo"].append(trozos.pop(0))
        actual["desc"].extend(trozos)
    cerrar()

    cuentas: dict = {}
    for f in filas:
        donde = f"Page {f['pagina']} ({f['fecha']})"
        tipo = limpiar(" ".join(f["tipo"]))
        if f["imp"] is None:
            # Fila sin importes: solo la información del contrato de cambio
            if tipo.upper().startswith("FOREIGN EXCHANGE") and f["cuenta2"] is None:
                continue
            avisos.append(f"{donde}: no amount found in: {f['texto'][:100]}")
            continue
        imp = f["imp"]
        importe = _importe(imp["importe"])
        if COMPROBAR_UNIDADES and abs(_importe(imp["unidades"]) - importe) > TOLERANCIA:
            avisos.append(f"{donde}: units {imp['unidades']} and amount {imp['importe']} do not match.")
        cuenta = f["cuenta2"] if CUENTA_DE == "abajo" else f["cuenta1"]
        if cuenta is None:
            avisos.append(f"{donde}: no account number below the transaction.")
            continue
        divisa = imp["div2"] or imp["div"]
        clave = f"{cuenta.replace('/', '-')}_{divisa}"
        ext = cuentas.get(clave)
        if ext is None:
            ext = cuentas[clave] = Extracto(banco=NOMBRE, cuenta=clave)
            ext.divisa = ""
        texto = limpiar(" ".join(d for d in f["desc"] if d))
        descripcion = tipo if texto.upper() in ("", tipo.upper()) else f"{tipo} {texto}"
        ext.movimientos.append(Movimiento(f["fecha"], descripcion, importe, None, donde))

    if not cuentas:
        e = Extracto(banco=NOMBRE)
        e.avisos = avisos or ["No transactions found."]
        return [e]
    resultado = list(cuentas.values())
    for ext in resultado:
        ext.movimientos.sort(key=lambda m: (m.fecha[6:], m.fecha[3:5], m.fecha[:2]))
    resultado[0].avisos.extend(avisos)  # problemas generales: bloquean la conversión
    for ext in resultado[1:]:
        ext.avisos.extend(avisos)
    return resultado
