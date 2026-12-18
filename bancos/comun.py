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


SIN_DESCRIPCION = "No description"
_SIMBOLOS = {"€": " EUR ", "£": " GBP ", "¥": " JPY ", "º": "o", "ª": "a", "ß": "ss",
             "æ": "ae", "Æ": "AE", "ø": "o", "Ø": "O", "đ": "d", "ł": "l", "Ł": "L", "–": "-", "—": "-",
             "‘": "'", "’": "'", "“": '"', "”": '"', "…": "..."}


def _reparar_mojibake(texto: str) -> str:
    """'Direcci√≥n' / 'DirecciÃ³n' (UTF-8 leído como Mac Roman / Windows-1252) -> 'Dirección'."""
    for codificacion in ("mac_roman", "cp1252"):
        try:
            arreglado = texto.encode(codificacion).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if arreglado != texto:
            return arreglado
    return texto


def descripcion_csv(texto) -> str:
    """Descripción que acepta el programa de contabilidad (Sage): solo ASCII (ó -> o, € -> EUR),
    sin '????' (letras que el archivo original ya había perdido), sin caracteres de control,
    nunca vacía y como mucho MAX_CARACTERES_DESCRIPCION caracteres."""
    import unicodedata
    texto = _reparar_mojibake(str(texto or ""))
    texto = "".join(_SIMBOLOS.get(c, c) for c in texto)
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    texto = re.sub(r"\?{2,}", " ", texto)
    texto = re.sub(r"[\x00-\x1f\x7f]", " ", texto)
    # Sin comas, comillas ni ';': así ninguna fila necesita ir entre comillas y cada fila
    # tiene siempre exactamente 3 columnas, aunque el importador no entienda las comillas.
    texto = re.sub(r'[,;"]', " ", texto)
    texto = limpiar(texto)
    if not re.search(r"[A-Za-z0-9]", texto):
        texto = SIN_DESCRIPCION
    return recortar(texto)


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
            w.writerow([m.fecha, descripcion_csv(m.descripcion), f"{m.importe:.2f}"])


# --------------------------------------------------------------------------- ficheros que no son extractos
def archivo_oculto(ruta) -> bool:
    """Ficheros del sistema que no son extractos aunque terminen en .pdf/.csv: los "._nombre.pdf" que
    crea el Mac en discos y carpetas compartidas (metadatos), ocultos (".algo"), y bloqueos de Office ("~$")."""
    nombre = Path(ruta).name
    return nombre.startswith((".", "~$")) or nombre.lower() in ("thumbs.db", "desktop.ini")


# --------------------------------------------------------------------------- texto de una página
# Algunos PDF no llevan espacios entre palabras: las separan solo con un hueco pequeño, y con la
# tolerancia normal de pdfplumber (3 pt) salen pegadas ("31October2023", "TransactionDetails").
# Una tolerancia menor las separa, pero en otros PDF parte palabras por el kerning ("W ithdrawal",
# "Sum m ary"). Por eso: se extrae normal y solo si el texto sale pegado se prueban tolerancias
# menores, quedándose con la que deja menos palabras pegadas + partidas.
_RE_PEGADA = re.compile(r"[a-z][A-Z]|[A-Z]{2}[a-z]{2}|\d[A-Za-z]{3,}\d|[A-Za-z]{16,}")
_RE_PARTIDA = re.compile(r"(?<![A-Za-z])[A-Za-z] (?=[a-z]{2})")
TOLERANCIAS = (2, 1.5, 1.2, 1, 0.8)


def _defectos(texto: str) -> tuple[int, int]:
    """(palabras que parecen varias pegadas, palabras que parecen partidas)."""
    return (sum(1 for t in texto.split() if _RE_PEGADA.search(t)), len(_RE_PARTIDA.findall(texto)))


def texto_pagina(page) -> str:
    """Texto de la página con sus posiciones (layout), igual para los lectores y el anonimizador."""
    return texto_pagina_info(page)[0]


def texto_pagina_info(page) -> tuple[str, bool]:
    """(texto, leído con OCR). Página escaneada (sin texto y con una imagen grande): en el Mac se lee con
    el OCR de macOS (bancos/ocr.py, 3.1.0); en Windows se queda sin texto, como antes."""
    base = page.extract_text(layout=True) or ""
    if len("".join(base.split())) < 200:
        try:
            from . import ocr
            if ocr.necesita(page, base):
                leido = ocr.texto(page)
                if len(leido.strip()) > len(base.strip()):
                    # the few digital words of the page go after the OCR text (detection keeps working)
                    return (leido + "\n" + base if base.strip() else leido), True
        except Exception:
            pass
    return _texto_layout(page, base), False


def _texto_layout(page, base: str) -> str:
    pegadas, partidas = _defectos(base)
    palabras = len(re.findall(r"[A-Za-z]{2,}", base))
    if pegadas < 5 or pegadas < 0.03 * palabras:
        return base                          # lo normal: el texto ya sale bien
    mejor, puntos = base, pegadas + partidas
    for tol in TOLERANCIAS:
        try:
            texto = page.extract_text(layout=True, x_tolerance=tol) or ""
        except Exception:
            continue
        p, q = _defectos(texto)
        if p + q < puntos:
            mejor, puntos = texto, p + q
    return mejor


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
