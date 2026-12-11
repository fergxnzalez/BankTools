"""Lector del "Account Summary" de Citi Private Bank (PDF digital apaisado). Reglas, sin IA.

Sección "Transaction Details" (después del resumen de cuentas; al final, texto legal):
    Transaction Value Transaction Type Description   Transaction Number  Debit  Credit  ... Balance
    Date        Date
    4/123456/001 Xxxxx Account                                  <- relación (se ignora)
    US Dollar 0/123456/037 CALL DEPOSITS USD USD IBAN GB.. SWIFT BIC ...     <- una cuenta + moneda
    23Jan25#                Opening Balance                                  0.00
    23Aug25# 17Aug25 Transfer to Deposit Transfer to Deposit FT25001 9,000,000.00 9,000,000.00
                     Deposit                                     <- continuación (tipo / descripción)
    13Nov25# 29Nov25 Withdrawal from ...                 FT25002 (7,481,080.40) 6,753,260.01
    25Dec25#                Closing Balance          (9,025,742.36) 9,078,821.15  72,802.66
  - Importe: el primer número del final de la fila; entre paréntesis = cargo (negativo).
    Si hay un segundo número, es el saldo (no aparece en todas las filas).
  - Cierre: total cargos, total abonos y saldo final (o solo el saldo si no hubo movimientos).
  - La cabecera de la cuenta se repite con "continued" al cambiar de página.
Comprobaciones: saldo inicial + importes = cada saldo mostrado y el saldo final; totales del cierre.
Salida: un CSV por cuenta y moneda (ARCHIVO_<cuenta>_<MONEDA>.csv).
"""

import re
from decimal import Decimal

from .comun import TOLERANCIA, Extracto, Movimiento, leer_importe, limpiar

NOMBRE = "Citi Private Bank (Account Summary)"

MESES = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}
FECHA = r"\d{2}[A-Za-z]{3}\d{2}"
CUENTA = r"\d/\d{6}/\d{3}"
IMPORTE = r"\(?-?[\d,]*\d\.\d{2}\)?"
RE_TABLA = re.compile(r"Transaction\s+Value\s+Transaction\s+Type\s+Description", re.I)
RE_CABECERA_CUENTA = re.compile(rf"^\s*(?P<nombre>.*?)\s*(?P<cuenta>{CUENTA})\s+(?P<tipo>.*?)\s+"
                                rf"(?P<div>[A-Z]{{3}})(?:\s+(?P=div))?\s+IBAN\b")
RE_RELACION = re.compile(rf"^\s*{CUENTA}\s+\S")
RE_FILA = re.compile(rf"^\s*(?P<fecha>{FECHA})#?\s+(?:(?P<valor>{FECHA})\s+)?(?P<resto>.*?)\s*$")
RE_FINAL_IMPORTES = re.compile(rf"(?:\s+{IMPORTE})+\s*$")
RE_NUM_TRANSACCION = re.compile(r"^[A-Z0-9][A-Z0-9-]{9,}$")
RE_DUPLICADO = re.compile(r"^(.{6,}?) \1\b")  # "Credit Interest Credit Interest" -> una vez

COMPROBAR_SALDOS = True  # se desactiva solo en pruebas con datos anonimizados (saldos aleatorios)


def detectar(texto: str) -> bool:
    t = texto.upper()
    return "ACCOUNT SUMMARY" in t and "CITI" in t and bool(RE_TABLA.search(texto))


def _fecha(f: str) -> str:
    mes = MESES.get(f[2:5].upper())
    return f"{f[:2]}/{mes:02d}/20{f[5:]}" if mes else f


def _importe(texto: str) -> Decimal:
    t = texto.strip()
    negativo = t.startswith("(") and t.endswith(")")
    valor = leer_importe(t.strip("()"))
    return -valor if negativo else valor


def _separar_importes(resto: str):
    """'Credit Interest FT1234567890 70.73 38,098.61' -> ('Credit Interest FT1234567890', ['70.73', '38,098.61'])"""
    m = RE_FINAL_IMPORTES.search(" " + resto)
    if not m:
        return resto, []
    return resto[:max(m.start() - 1, 0)].strip(), m.group(0).split()


def _descripcion(texto: str, continuaciones: list[str]) -> str:
    palabras = texto.split()
    if palabras and RE_NUM_TRANSACCION.match(palabras[-1]):
        palabras = palabras[:-1]  # número de transacción
    texto = " ".join(palabras)
    for c in continuaciones:
        if not texto.endswith(c):  # la continuación del tipo suele repetir el final ("Deposit", "(DR)")
            texto += " " + c
    return limpiar(RE_DUPLICADO.sub(r"\1", limpiar(texto)))


def leer(lineas: list[str], ruta_pdf=None) -> list[Extracto]:
    cuentas: dict[str, dict] = {}
    actual = None          # cuenta en curso
    mov = None             # movimiento en curso (para las continuaciones)
    en_tabla, pagina, margen = False, 0, None
    avisos = []

    def cerrar_mov():
        nonlocal mov
        if mov is not None:
            mov["cuenta"]["movs"].append(mov)
        mov = None

    for linea in lineas:
        if linea.startswith("===== PÁGINA"):
            pagina += 1           # el movimiento sigue abierto: su descripción puede seguir en esta página
            en_tabla = False
            continue
        if RE_TABLA.search(linea):
            en_tabla = True
            continue
        if not en_tabla or not linea.strip():
            continue
        texto = linea.strip()
        sangria = len(linea) - len(linea.lstrip())
        if re.match(r"^Date\s+Date$", texto) or texto.lower() == "continued":
            continue
        cab = RE_CABECERA_CUENTA.match(linea)
        if cab:
            clave = f"{cab['cuenta'].replace('/', '-')}_{cab['div']}"
            sigue = "continued" in texto.lower() and mov is not None and mov["cuenta"]["clave"] == clave
            if not sigue:
                cerrar_mov()  # cuenta nueva (si es la misma con "continued", el movimiento sigue abierto)
            actual = cuentas.setdefault(clave, {"clave": clave, "inicial": None, "final": None,
                                                "totales": None, "movs": [], "pagina": pagina})
            margen = sangria
            continue
        fila = RE_FILA.match(linea) if margen is None or sangria <= margen + 2 else None
        if fila:
            cerrar_mov()
            if actual is None:
                avisos.append(f"Page {pagina}: row before any account header: {texto[:60]}")
                continue
            resto, numeros = _separar_importes(fila["resto"])
            donde = f"Page {pagina} ({_fecha(fila['fecha'])})"
            bajo = resto.lower()
            if bajo.startswith("opening balance"):
                if len(numeros) != 1:
                    avisos.append(f"{donde}: opening balance not understood.")
                else:
                    actual["inicial"] = _importe(numeros[0])
                continue
            if bajo.startswith("closing balance"):
                if len(numeros) == 1:
                    actual["final"] = _importe(numeros[0])
                elif len(numeros) == 3:
                    actual["totales"] = (abs(_importe(numeros[0])), _importe(numeros[1]))
                    actual["final"] = _importe(numeros[2])
                else:
                    avisos.append(f"{donde}: closing balance not understood.")
                continue
            if not numeros or len(numeros) > 2:
                avisos.append(f"{donde}: amounts not understood in a transaction.")
                continue
            mov = {"cuenta": actual, "fecha": _fecha(fila["fecha"]), "texto": resto, "cont": [],
                   "importe": _importe(numeros[0]),
                   "saldo": _importe(numeros[1]) if len(numeros) == 2 else None, "donde": donde}
            continue
        if RE_RELACION.match(linea):
            continue  # línea de la relación ("4/123456/001 Xxxxx Account"): no es un movimiento
        if margen is not None and sangria <= margen + 2:
            en_tabla = False  # texto pegado al margen que no es fila ni cabecera: notas / pie de página
            continue
        if mov is not None:
            mov["cont"].append(limpiar(texto))
    cerrar_mov()

    resultado = []
    for c in cuentas.values():
        ext = Extracto(banco=NOMBRE, cuenta=c["clave"])
        ext.divisa = ""
        ext.avisos = list(avisos)
        acumulado = c["inicial"]
        if acumulado is None:
            ext.avisos.append(f"Account {c['clave']}: no Opening Balance.")
        for m in c["movs"]:
            ext.movimientos.append(Movimiento(m["fecha"], _descripcion(m["texto"], m["cont"]),
                                              m["importe"], None, m["donde"]))
            if acumulado is not None:
                acumulado += m["importe"]
                if COMPROBAR_SALDOS and m["saldo"] is not None and abs(acumulado - m["saldo"]) > TOLERANCIA:
                    ext.avisos.append(f"{m['donde']}: calculated balance {acumulado} does not match the "
                                      f"statement balance {m['saldo']}.")
                    acumulado = m["saldo"]
        if COMPROBAR_SALDOS:
            ext.saldo_inicial = c["inicial"]
            ext.saldo_final = c["final"]
            if c["totales"]:
                ext.total_retiros, ext.total_ingresos = c["totales"]
            if c["final"] is not None and acumulado is not None and abs(acumulado - c["final"]) > TOLERANCIA:
                ext.avisos.append(f"Account {c['clave']}: calculated closing balance {acumulado} does not "
                                  f"match the statement {c['final']}.")
        resultado.append(ext)
    if not resultado:
        e = Extracto(banco=NOMBRE)
        e.avisos = avisos or ["No accounts found."]
        return [e]
    return resultado
