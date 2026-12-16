"""Lector del Excel de cuentas HSBC Premier que lleva el cliente (.xls o .xlsx).

Una hoja por cuenta ("hkd savings", "hkd current", "eur", "usd"...). En cada hoja:
    fila de título (p.ej. "HKD savings")
    fecha | CONCEPTO | DEBE | HABER  [| nota]
    ...movimientos...
    (abajo) totales de DEBE y HABER, "SALDOS" y "OK"   -> no son movimientos

- DEBE = entra dinero (+), HABER = sale dinero (-). Si una fila tiene las dos, son DOS movimientos.
- Todas las hojas comparten las mismas fechas y conceptos: en cada hoja solo cuentan las filas con
  importe en DEBE o HABER.
- "Saldo inicial" es un movimiento más (3.0.7): es el primer dinero de la cuenta y tiene que estar en
  el CSV para que la suma cuadre con el saldo del banco. El saldo de apertura queda en 0.
- No hay columna de saldo: cada movimiento sale tal cual, sin sumarse con otros.
- Una fila con importe pero sin fecha (entre filas con fecha) usa la fecha de la fila de arriba y
  se avisa en el registro. Lo que hay debajo de la última fecha (totales, SALDOS) no se lee.
- La nota de la 5.ª columna, si la hay, se añade a la descripción.
El banco es "HSBC Premier" y las cuentas se llaman como las de los PDF (account_names): las filas
del Excel y las de los PDF de la misma cuenta quedan juntas en la Library.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from .comun import Extracto, Movimiento, limpiar

NOMBRE = "HSBC Premier Excel"   # en la Library: banco "HSBC Premier" (account_names.bank)

_FECHA = {"fecha", "date", "fecha valor", "value date"}
_CONCEPTO = {"concepto", "descripcion", "description", "details", "transaction details"}
_DEBE = {"debe", "debit", "deposit", "deposits", "ingresos", "entradas"}
_HABER = {"haber", "credit", "withdrawal", "withdrawals", "pagos", "salidas"}
_SALDO_INICIAL = re.compile(r"saldo\s+(inicial|anterior)|opening\s+balance|b\s*/\s*f\s+balance|^\s*\w+\s+inicial\s*$",
                            re.I)


def _norm(valor) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or "")).encode("ascii", "ignore").decode()
    return " ".join(texto.lower().split())


def _cabecera(filas) -> tuple[int, dict] | None:
    """(fila de la cabecera, {'fecha': col, 'concepto': col, 'debe': col, 'haber': col}) o None."""
    for i, fila in enumerate(filas[:15]):
        nombres = [_norm(c) for c in fila]
        cols = {}
        for clave, validos in (("fecha", _FECHA), ("concepto", _CONCEPTO), ("debe", _DEBE), ("haber", _HABER)):
            col = next((j for j, n in enumerate(nombres) if n in validos), None)
            if col is None:
                break
            cols[clave] = col
        else:
            return i, cols
    return None


def _cuentas(hojas: dict) -> list[tuple[str, int, dict]]:
    """[(nombre de la hoja, fila de cabecera, columnas)] de las hojas con formato DEBE / HABER."""
    out = []
    for nombre, filas in hojas.items():
        if str(nombre).startswith("_"):          # p.ej. _ANONYMIZER_INFO
            continue
        cab = _cabecera(filas)
        if cab:
            out.append((nombre, *cab))
    return out


def detectar_excel(hojas: dict, ruta=None) -> bool:
    """Excel de cuentas HSBC: hojas fecha / concepto / debe / haber, y "HSBC" en el nombre del archivo
    o hojas de cuentas Savings / Current (como las de los extractos HSBC Premier)."""
    cuentas = _cuentas(hojas)
    if not cuentas:
        return False
    if ruta is not None and "HSBC" in str(getattr(ruta, "name", ruta)).upper():
        return True
    return any(re.search(r"saving|current", _norm(n)) for n, _, _ in cuentas)


def _celda(fila, col):
    return fila[col] if col < len(fila) else None


def _fecha(valor) -> str | None:
    if isinstance(valor, datetime):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    texto = str(valor or "").strip().split(" ")[0]
    for formato in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(texto, formato).strftime("%d/%m/%Y")
        except ValueError:
            continue
    return None


def _importe(valor) -> Decimal | None:
    """Número de la celda (None si está vacía). ValueError si hay texto que no es un importe."""
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        return None
    if isinstance(valor, bool):
        raise ValueError(f"invalid amount: {valor!r}")
    if isinstance(valor, (int, float)):
        d = Decimal(repr(float(valor))) if isinstance(valor, float) else Decimal(valor)
    else:
        texto = str(valor).strip().replace(" ", "")
        if re.fullmatch(r"-?[\d.]+,\d{1,2}", texto):        # 1.234,56 (formato español)
            texto = texto.replace(".", "").replace(",", ".")
        try:
            d = Decimal(texto.replace(",", ""))
        except InvalidOperation:
            raise ValueError(f"invalid amount: {valor!r}")
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def leer_excel(hojas: dict, ruta=None) -> list[Extracto]:
    extractos = []
    for nombre, cab, cols in _cuentas(hojas):
        filas = hojas[nombre]
        ultima = max((i for i, f in enumerate(filas) if i > cab and _fecha(_celda(f, cols["fecha"]))), default=cab)
        nota_col = max(cols.values()) + 1
        ext = Extracto(banco=NOMBRE, cuenta=" ".join(str(nombre).split()))
        ext.notas = []                      # avisos que no impiden crear el CSV (se ven en el registro)
        fecha_previa, saldo_inicial = None, None
        for i in range(cab + 1, ultima + 1):
            fila = filas[i]
            donde = f"Sheet '{nombre}' row {i + 1}"
            try:
                debe = _importe(_celda(fila, cols["debe"]))
                haber = _importe(_celda(fila, cols["haber"]))
            except ValueError as e:
                ext.avisos.append(f"{donde}: {e}.")
                continue
            fecha = _fecha(_celda(fila, cols["fecha"]))
            if fecha is None and (debe or haber):
                if fecha_previa is None:
                    ext.avisos.append(f"{donde}: amount without a date.")
                    continue
                fecha = fecha_previa
                ext.notas.append(f"{donde}: no date, the date of the row above ({fecha}) was used.")
            if fecha is not None:
                fecha_previa = fecha
            if not debe and not haber:
                continue
            concepto = limpiar(str(_celda(fila, cols["concepto"]) or ""))
            nota = _celda(fila, nota_col)
            if nota is not None and str(nota).strip():
                concepto = limpiar(f"{concepto} - {nota}" if concepto else str(nota))
            if _SALDO_INICIAL.search(concepto) and not ext.movimientos and saldo_inicial is None:
                saldo_inicial = Decimal("0")     # the row is still a transaction (3.0.7), see below
            for importe in ((debe, 1), (haber, -1)):
                if importe[0]:
                    ext.movimientos.append(Movimiento(fecha, concepto, importe[0] * importe[1], None, donde))
        # 3.0.7: "Saldo inicial" is a transaction like the others (the first money of the account):
        # before, it was only the opening balance and that row was missing from the CSV and the Library,
        # so the account never added up to the bank's balance. The opening balance is then 0.
        ext.saldo_inicial = saldo_inicial
        neto = sum((m.importe for m in ext.movimientos), Decimal("0"))
        if saldo_inicial is not None:
            ext.saldo_final = saldo_inicial + neto
        # "SALDOS" de abajo: solo se compara (lo calcula el Excel del cliente; no impide el CSV)
        for fila in filas[ultima + 1:]:
            celdas = list(fila)
            j = next((k for k, c in enumerate(celdas) if _norm(c) in ("saldos", "saldo", "saldo final")), None)
            if j is None:
                continue
            try:
                hoja_saldo = next((_importe(c) for c in celdas[j + 1:] if _importe(c) is not None), None)
            except ValueError:
                hoja_saldo = None
            calculado = (saldo_inicial or 0) + neto
            if hoja_saldo is not None and abs(hoja_saldo - calculado) > Decimal("0.01"):
                ext.notas.append(f"Sheet '{nombre}': the SALDOS cell says {hoja_saldo}, the rows add up to "
                                 f"{calculado} (check the Excel).")
            break
        extractos.append(ext)
    return extractos
