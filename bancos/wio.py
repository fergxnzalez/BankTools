"""Lector de los CSV de movimientos de Wio Bank.

Cabecera:
  Account name, Account type, Account IBAN, Account number, Card number, Account currency,
  Transaction type, Date, Ref. number, Description, Amount, Balance, Original ref. number, Notes

- Un mismo CSV trae VARIAS cuentas mezcladas (corriente, ahorro, "saving spaces"...) y una
  cuenta puede tener varias divisas. Se separan por número de cuenta + divisa
  -> un CSV de salida por cada una: NOMBRE_<número de cuenta>.csv
  (si ese número tiene varias divisas: NOMBRE_<número>_<DIVISA>.csv).
- Date: AAAA-MM-DD -> DD/MM/AAAA.
- Amount: ya viene con signo (negativo = salida) -> se usa tal cual.
- Balance: saldo tras cada movimiento. Sirve para comprobar que todo cuadra y para poner las
  filas en orden cronológico (aunque el banco las liste de la más nueva a la más antigua o
  haya varias el mismo día): se encadenan saldo anterior + importe = saldo.
"""

import re
from datetime import datetime
from decimal import Decimal

from .comun import TOLERANCIA, Extracto, Movimiento, comprobar, leer_importe, limpiar

NOMBRE = "Wio"

NECESARIAS = {"account number", "account currency", "date", "description", "amount", "balance"}
FORMATOS_FECHA = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d")


def detectar_csv(cabecera: list[str]) -> bool:
    columnas = {c.strip().lower() for c in cabecera}
    return NECESARIAS <= columnas and "transaction type" in columnas


def _fecha(texto: str) -> str:
    texto = (texto or "").strip().split(" ")[0].split("T")[0]  # por si trae hora
    for formato in FORMATOS_FECHA:
        try:
            return datetime.strptime(texto, formato).strftime("%d/%m/%Y")
        except ValueError:
            continue
    return texto  # se deja tal cual: la comprobación avisará de que no es válida


def _fallos(movs: list[Movimiento]) -> int:
    """Cuántas filas no cuadran (saldo anterior + importe = saldo) en este orden."""
    return sum(
        1 for a, b in zip(movs, movs[1:])
        if a.saldo is not None and b.saldo is not None and abs(a.saldo + b.importe - b.saldo) > TOLERANCIA
    )


def _encadenar(movs: list[Movimiento]) -> list[Movimiento] | None:
    """Reconstruye el orden real usando los saldos: cada movimiento debe cumplir
    saldo anterior + importe = su saldo. Sirve aunque haya varios el mismo día en
    cualquier orden. Devuelve None si no se puede encadenar todo."""
    if any(m.saldo is None for m in movs):
        return None
    saldos = [m.saldo for m in movs]
    # Candidatos a primero: aquellos cuyo saldo anterior no es el saldo de ningún otro movimiento
    inicios = [m for m in movs if not any(abs((m.saldo - m.importe) - s) <= TOLERANCIA for s in saldos)]
    for inicio in inicios + [m for m in movs if m not in inicios]:
        cadena, quedan = [inicio], [m for m in movs if m is not inicio]
        while quedan:
            ultimo = cadena[-1].saldo
            siguientes = [m for m in quedan if abs(ultimo + m.importe - m.saldo) <= TOLERANCIA]
            if not siguientes:
                break
            siguiente = min(siguientes, key=lambda m: _fecha_orden(m.fecha))
            cadena.append(siguiente)
            quedan.remove(siguiente)
        if not quedan:
            return cadena
    return None


def _fecha_orden(fecha: str):
    try:
        return datetime.strptime(fecha, "%d/%m/%Y")
    except ValueError:
        return datetime.max


def _ordenar(movs: list[Movimiento]) -> list[Movimiento]:
    """Devuelve los movimientos en orden cronológico (del más antiguo al más nuevo)."""
    if len(movs) < 2:
        return movs
    cadena = _encadenar(movs)
    if cadena is not None:
        return cadena
    # No se ha podido encadenar: se usa el orden del archivo (o al revés) y la comprobación
    # de saldos avisará de las filas que no cuadran.
    al_reves = list(reversed(movs))
    f_tal_cual, f_al_reves = _fallos(movs), _fallos(al_reves)
    if f_al_reves != f_tal_cual:
        return al_reves if f_al_reves < f_tal_cual else movs
    return al_reves if _fecha_orden(movs[0].fecha) > _fecha_orden(movs[-1].fecha) else movs


# --------------------------------------------------------------------------- PDF (3.0.9)
# Monthly statement PDF: page 1 = Summary of Accounts / Summary of Savings; then each account starts
# with its own header (right column):
#     ACCOUNT HOLDER NAME CURRENCY  INTEREST RATE   -> (holder)  AED  0%
#     ACCOUNT TYPE                                  -> CURRENT ACCOUNT / FLEXIBLE SAVINGS / FIXED DEPOSIT ...
#     ACCOUNT NAME                                  -> USD account / WIO AED SAVINGS ACCOUNT ...
#     ACCOUNT NUMBER                                -> 1234567890
#     OPENING BALANCE CLOSING BALANCE               -> 0   6,000,000
#     Date  Ref. Number  Description  Amount (Incl. VAT)  Balance
#     26/11/2024 P123456789 From JOHN SMITH   367,000   367,000
# A table can go on to the next page without a new header (same account).
# The accounts are named "<number>" with divisa "<currency> <type>"; statements._join_wio turns them
# into the 5 accounts (AED / USD / EUR Current, AED / USD Savings).

_NUM = r"-?\d{1,3}(?:,\d{3})*(?:\.\d+)?-?|-?\d+(?:\.\d+)?-?"
_FILA = re.compile(rf"^\s*(\d{{2}}/\d{{2}}/\d{{4}})\s+(.*?)\s+({_NUM})\s+({_NUM})\s*$")
_REF = re.compile(r"^[A-Z]{1,4}[0-9X]{5,}\S*$")
_ARABE = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")
_DIVISAS = r"\b(AED|USD|EUR|GBP|CHF|JPY|CNY|HKD|SAR|INR|CAD|AUD|SGD)\b"
_FIN_TABLA = re.compile(r"account statement and report|Page \d+ of \d+|Wio Bank customer service|"
                        r"bank is (?:regulated|x+)", re.I)
_CABECERA_TABLA = re.compile(r"^(?:Date\b|Amount\b|\(.*VAT\)|Balance\b)", re.I)


def detectar(texto: str) -> bool:
    t = texto.upper()
    return re.search(r"\bWIO\b", t) is not None and "OPENING BALANCE" in t and "ACCOUNT TYPE" in t


def _debajo(lineas, i, col, patron, ancho=45):
    """Primer acierto de 'patron' en las 3 líneas bajo lineas[i], desde la columna de la etiqueta."""
    for linea in lineas[i + 1:i + 4]:
        if linea.startswith("====="):
            return None
        trozo = linea[max(col - 2, 0):max(col - 2, 0) + ancho]
        if _ARABE.search(trozo) and not re.search(r"[A-Za-z0-9]", _ARABE.sub("", trozo)):
            continue                                     # la línea de la etiqueta en árabe
        m = re.search(patron, trozo)
        if m:
            return m
    return None


def _cerrar(ext: Extracto | None, cab: dict) -> None:
    if ext is None:
        return
    divisa, tipo = cab.get("divisa", ""), cab.get("tipo", "")
    numero, nombre = cab.get("numero", ""), cab.get("nombre", "")
    ext.cuenta = numero if re.search(r"\d", numero) else (nombre or numero or f"{divisa} {tipo}".strip())
    ext.divisa = f"{divisa} {tipo}".strip()
    if len(ext.movimientos) > 1 and comprobar(ext):
        # El orden del PDF no cuadra: se prueba a encadenarlos por saldos (como en los CSV)
        tal_cual = list(ext.movimientos)
        errores = len(comprobar(ext))
        ext.movimientos = _ordenar(tal_cual)
        if len(comprobar(ext)) >= errores:
            ext.movimientos = tal_cual


def leer(lineas: list[str], ruta_pdf=None) -> list[Extracto]:
    lineas = [str(l) for l in lineas]
    extractos: list[Extracto] = []
    ext, cab = None, {}
    en_tabla, pagina, n_linea = False, 0, 0
    for i, linea in enumerate(lineas):
        if linea.startswith("====="):
            m = re.search(r"\d+", linea)
            pagina, n_linea, en_tabla = (int(m.group(0)) if m else pagina + 1), 0, False
            continue
        n_linea += 1
        upper = linea.upper()
        m = re.search(r"NAME\s+CURRENCY", upper)
        if m:                                            # cabecera de una cuenta nueva
            _cerrar(ext, cab)
            ext, cab, en_tabla = Extracto(banco=NOMBRE), {}, False
            extractos.append(ext)
            col = upper.find("CURRENCY", m.start())
            d = _debajo(lineas, i, col, _DIVISAS, 12)
            if d:
                cab["divisa"] = d.group(1)
            continue
        if ext is None:
            continue                                     # página 1 (resúmenes)
        for etiqueta, clave in (("ACCOUNT TYPE", "tipo"), ("ACCOUNT NAME", "nombre"), ("ACCOUNT NUMBER", "numero")):
            col = upper.find(etiqueta)
            if col >= 0 and "INTEREST" not in upper and clave not in cab:
                d = _debajo(lineas, i, col, r"\S.*\S|\S")
                if d:
                    cab[clave] = limpiar(d.group(0)).upper() if clave != "nombre" else limpiar(d.group(0))
                break
        if "OPENING BALANCE" in upper and "CLOSING BALANCE" in upper:
            for siguiente in lineas[i + 1:i + 4]:
                nums = re.findall(rf"(?<![\w/]){_NUM}(?![\w/])", _ARABE.sub(" ", siguiente))
                if len(nums) == 2:
                    ext.saldo_inicial, ext.saldo_final = leer_importe(nums[0]), leer_importe(nums[1])
                    break
            continue
        if re.match(r"\s*Date\s+Ref", linea, re.I):
            en_tabla = True
            continue
        if _FIN_TABLA.search(linea):
            en_tabla = False
            continue
        f = _FILA.match(linea)
        if f:
            fecha, texto, importe, saldo = f.groups()
            partes = texto.split(None, 1)
            if len(partes) == 2 and _REF.match(partes[0]):
                texto = partes[1]
            try:
                mov = Movimiento(fecha, limpiar(texto), leer_importe(importe), leer_importe(saldo),
                                 f"Page {pagina}, line {n_linea}")
            except ValueError as e:
                ext.avisos.append(f"Page {pagina}, line {n_linea}: {e}")
                continue
            ext.movimientos.append(mov)
            en_tabla = True
            continue
        # Descripción partida en varias líneas: el resto va a la fila de arriba
        resto = linea.strip()
        if (en_tabla and ext.movimientos and resto and re.search(r"[A-Za-z]", resto)
                and not _ARABE.search(resto) and not _CABECERA_TABLA.match(resto)):
            ultimo = ext.movimientos[-1]
            ultimo.descripcion = limpiar(f"{ultimo.descripcion} {resto}")
    _cerrar(ext, cab)
    return extractos


def leer_csv(filas: list[dict]) -> list[Extracto]:
    grupos: dict[tuple[str, str], list[Movimiento]] = {}
    tipos: dict[tuple[str, str], str] = {}
    avisos: dict[tuple[str, str], list[str]] = {}

    for i, fila in enumerate(filas, start=2):  # fila 1 = cabecera
        f = {(k or "").strip().lower(): (v or "").strip() for k, v in fila.items()}
        if not any(f.values()):
            continue  # fila vacía
        numero = f.get("account number", "") or "SIN_NUMERO"
        divisa = f.get("account currency", "") or "XXX"
        clave = (numero, divisa)
        tipos.setdefault(clave, f.get("account type", ""))
        try:
            importe = leer_importe(f["amount"])
            saldo = leer_importe(f["balance"]) if f.get("balance") else None
        except (ValueError, KeyError) as e:
            avisos.setdefault(clave, []).append(f"Row {i}: invalid amount or balance ({e}).")
            continue
        grupos.setdefault(clave, []).append(
            Movimiento(_fecha(f.get("date", "")), limpiar(f.get("description", "")), importe, saldo, f"Row {i}")
        )

    divisas_por_numero: dict[str, set] = {}
    for numero, divisa in grupos:
        divisas_por_numero.setdefault(numero, set()).add(divisa)

    extractos = []
    for (numero, divisa), movs in grupos.items():
        nombre = numero if len(divisas_por_numero[numero]) == 1 else f"{numero}_{divisa}"
        ext = Extracto(banco=NOMBRE, cuenta=nombre)
        ext.divisa = f"{divisa} {tipos.get((numero, divisa), '')}".strip()
        ext.movimientos = _ordenar(movs)
        primero, ultimo = ext.movimientos[0], ext.movimientos[-1]
        if primero.saldo is not None and ultimo.saldo is not None:
            ext.saldo_inicial = primero.saldo - primero.importe
            ext.saldo_final = ultimo.saldo
        ext.avisos = avisos.get((numero, divisa), [])
        extractos.append(ext)
    return extractos
