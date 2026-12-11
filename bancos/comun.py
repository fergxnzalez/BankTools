"""Piezas comunes a todos los bancos: el movimiento, la lectura de importes,
las comprobaciones y la escritura del CSV final (Date,Description,Amount)."""

import csv
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

TOLERANCIA = Decimal("0.005")
MAX_CARACTERES_DESCRIPCION = 90  # límite del programa de contabilidad (para TODOS los bancos)


def recortar(texto: str, maximo: int = MAX_CARACTERES_DESCRIPCION) -> str:
    """Deja la descripción en 'maximo' caracteres como mucho, cortando entre palabras si se puede."""
    if len(texto) <= maximo:
        return texto
    corte = texto[:maximo + 1].rfind(" ")
    return (texto[:corte] if corte > 0 else texto[:maximo]).rstrip()


@dataclass
class Movimiento:
    fecha: str                 # DD/MM/AAAA
    descripcion: str
    importe: Decimal           # negativo = pago/cargo, positivo = ingreso
    saldo: Decimal | None      # saldo tras el movimiento (si el banco lo da)
    donde: str                 # dónde está en el extracto (para avisar de errores)


@dataclass
class Extracto:
    banco: str
    cuenta: str = ""                      # p.ej. "AED": se añade al nombre del CSV si hay varias cuentas
    saldo_inicial: Decimal | None = None
    saldo_final: Decimal | None = None
    movimientos: list[Movimiento] = field(default_factory=list)
    total_retiros: Decimal | None = None  # si el extracto da totales, se comprueban también
    total_ingresos: Decimal | None = None
    avisos: list[str] = field(default_factory=list)  # problemas detectados al leer


def leer_importe(texto: str) -> Decimal:
    """'1,234.56' -> 1234.56 ; '1,234.56-' o '-1,234.56' -> -1234.56"""
    t = texto.strip().replace(" ", "")
    negativo = t.startswith("-") or t.endswith("-")
    t = t.strip("-").replace(",", "")
    try:
        valor = Decimal(t)
    except InvalidOperation:
        raise ValueError(f"invalid amount: {texto!r}")
    return -valor if negativo else valor


def limpiar(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip()


def comprobar(ext: Extracto) -> list[str]:
    """Devuelve la lista de problemas encontrados. Vacía = todo cuadra."""
    errores = list(ext.avisos)
    if not ext.movimientos:
        errores.append("No transactions found.")
        return errores

    for m in ext.movimientos:
        try:
            datetime.strptime(m.fecha, "%d/%m/%Y")
        except ValueError:
            errores.append(f"{m.donde}: invalid date '{m.fecha}'.")

    # Saldo a saldo: saldo anterior + importe = saldo de la fila
    previo = ext.saldo_inicial
    if previo is None and ext.movimientos[0].saldo is not None:
        previo = ext.movimientos[0].saldo - ext.movimientos[0].importe
    for m in ext.movimientos:
        if previo is None:                 # nada con que comparar: se sigue desde el saldo de esta fila
            previo = m.saldo
            continue
        calculado = previo + m.importe
        if m.saldo is None:                # fila sin saldo: se sigue con el saldo calculado
            previo = calculado
            continue
        if abs(calculado - m.saldo) > TOLERANCIA:
            errores.append(
                f"{m.donde}: balance does not match ({previo} + {m.importe} ≠ {m.saldo})."
            )
        previo = m.saldo

    if ext.total_retiros is not None:
        retiros = -sum((m.importe for m in ext.movimientos if m.importe < 0), Decimal("0"))
        if abs(retiros - ext.total_retiros) > TOLERANCIA:
            errores.append(f"Sum of withdrawals ({retiros}) does not match the statement TOTAL ({ext.total_retiros}).")
    if ext.total_ingresos is not None:
        ingresos = sum((m.importe for m in ext.movimientos if m.importe > 0), Decimal("0"))
        if abs(ingresos - ext.total_ingresos) > TOLERANCIA:
            errores.append(f"Sum of deposits ({ingresos}) does not match the statement TOTAL ({ext.total_ingresos}).")

    if ext.saldo_final is not None and previo is not None:
        if abs(previo - ext.saldo_final) > TOLERANCIA:
            errores.append(
                f"Calculated closing balance ({previo}) does not match the statement ({ext.saldo_final})."
            )
    return errores


def escribir_csv(ext: Extracto, ruta: Path) -> None:
    """Formato del programa de contabilidad: Date,Description,Amount con coma, punto decimal, CRLF."""
    with open(ruta, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\r\n")
        w.writerow(["Date", "Description", "Amount"])
        for m in ext.movimientos:
            w.writerow([m.fecha, recortar(m.descripcion), f"{m.importe:.2f}"])


# --------------------------------------------------------------------------- texto de una página
def _tolerancia_palabras(page) -> float | None:
    """Algunos PDF no llevan espacios entre palabras: las separan solo con un hueco pequeño. Con la
    tolerancia por defecto de pdfplumber (3 pt) esas palabras salen pegadas ("31October2023",
    "CREDITCARDPAYMENT"). Devuelve una tolerancia menor si el PDF es de ese tipo (None = la normal)."""
    chars = page.chars
    huecos, tamanos = [], []
    for a, b in zip(chars, chars[1:]):
        if a["text"].isspace() or b["text"].isspace():
            continue                       # con un espacio de verdad entre medias, ya se separan
        if abs(a["top"] - b["top"]) > 1 or b["x0"] <= a["x0"]:
            continue                       # otra línea u otro bloque
        huecos.append((b["x0"] - a["x1"], a.get("size") or 8))
        tamanos.append(a.get("size") or 8)
    if not huecos:
        return None
    tamanos.sort()
    tol = max(0.5, 0.1 * tamanos[len(tamanos) // 2])   # dentro de una palabra el hueco es casi 0
    if tol >= 3:
        return None
    sin_espacio = sum(1 for h, _ in huecos if tol < h < 3)
    if sin_espacio >= 10 and sin_espacio >= 0.02 * len(huecos):
        return tol
    return None


def texto_pagina(page) -> str:
    """Texto de la página con sus posiciones (layout), igual para los lectores y el anonimizador."""
    try:
        tol = _tolerancia_palabras(page)
    except Exception:
        tol = None
    if tol is None:
        return page.extract_text(layout=True) or ""
    return page.extract_text(layout=True, x_tolerance=tol) or ""


# --------------------------------------------------------------------------- PDF con contraseña
# Contraseña que ha funcionado para cada PDF (solo en memoria, nunca se guarda en disco).
CONTRASENAS: dict[str, str] = {}


class PasswordRequired(Exception):
    """El PDF tiene contraseña y no se ha dado ninguna correcta (mensaje en inglés: lo ve el usuario)."""

    def __init__(self, ruta, probadas: bool):
        self.ruta, self.probadas = Path(ruta), probadas
        super().__init__(f"{Path(ruta).name}: " + ("wrong password." if probadas
                                                   else "the PDF is protected with a password."))


def _es_error_contrasena(e: Exception) -> bool:
    return "PDFPasswordIncorrect" in repr(e) or "PDFPasswordIncorrect" in repr(getattr(e, "args", ""))


def probar_contrasenas(ruta, candidatas=()) -> str:
    """Devuelve la contraseña con la que se abre el PDF ("" = no necesita) y la recuerda.
    Prueba primero sin contraseña (los PDF con solo restricciones fallan si se les da una)."""
    import pdfplumber
    clave = str(Path(ruta).resolve())
    orden = [""] + [c for c in ([CONTRASENAS.get(clave)] + list(candidatas)) if c]
    for c in dict.fromkeys(orden):
        try:
            with pdfplumber.open(ruta, password=c):
                CONTRASENAS[clave] = c
                return c
        except Exception as e:
            if not _es_error_contrasena(e):
                raise
    raise PasswordRequired(ruta, probadas=len(orden) > 1)


def abrir_pdf(ruta, candidatas=()):
    """pdfplumber.open() con la contraseña correcta (lanza PasswordRequired si no la hay)."""
    import pdfplumber
    return pdfplumber.open(ruta, password=probar_contrasenas(ruta, candidatas))
