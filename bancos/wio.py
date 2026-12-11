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

from datetime import datetime
from decimal import Decimal

from .comun import TOLERANCIA, Extracto, Movimiento, leer_importe, limpiar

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
