"""Lector de extractos Citigold (Citibank). PDF digital, se lee con reglas (sin IA).

Estructura:
- Página 1: resumen de cuentas (tipo, número, divisa, saldo).
- Después, un bloque por cuenta (normalmente AED, USD y EUR):
      <tipo de cuenta> <número> <DIVISA>
      IBAN Number: ...
      Transactions ...
      dd/mm/aaaa dd/mm/aaaa <saldo inicial>                      (solo saldo)
      dd/mm/aaaa dd/mm/aaaa <concepto> <importe> <saldo>         (movimiento)
                 <continuación del concepto>
      dd/mm/aaaa <saldo de cierre>                               (una fecha y un importe)
      TOTAL <total retiros> <total depósitos>

En cada fila solo aparecen el importe y el saldo, así que el signo (retiro o depósito)
se deduce de cómo cambia el saldo. Luego se comprueba con el saldo de cierre y con los
dos totales de la fila TOTAL.

Devuelve una lista de extractos, uno por cuenta -> un CSV por cuenta con el número de cuenta
en el nombre (p.ej. BankStatement_Jan2022_1234567890.csv).
"""

import re
from collections import Counter
from decimal import Decimal

import pdfplumber

from .comun import TOLERANCIA, Extracto, Movimiento, leer_importe, limpiar, recortar
from .comun import abrir_pdf

NOMBRE = "Citigold"

FECHA = r"\d{2}/\d{2}/\d{4}"
IMP = r"-?\d{1,3}(?:,\d{3})*\.\d{2}-?"

RE_CUENTA = re.compile(r"^\s*\S+\s+(?P<num>\d{6,})\s+(?P<div>[A-Z]{3})\s*$")
RE_IBAN = re.compile(r"IBAN\s+Number\s*:", re.I)
RE_SALDO_INICIAL = re.compile(rf"^\s*(?P<f>{FECHA})\s+{FECHA}\s+(?P<desc>.*?)\s*(?P<saldo>{IMP})\s*$")
RE_MOV = re.compile(rf"^\s*(?P<f>{FECHA})\s+{FECHA}\s+(?P<desc>.*?)\s+(?P<imp>{IMP})\s+(?P<saldo>{IMP})\s*$")
RE_CIERRE = re.compile(rf"^\s*(?P<f>{FECHA})\s+(?P<desc>\D*?)\s+(?P<saldo>{IMP})\s*$")
RE_TOTAL = re.compile(rf"^\s*TOTAL\s+(?P<ret>{IMP})\s+(?P<dep>{IMP})\s*$", re.I)
RE_PAGINA = re.compile(r"^===== PÁGINA")

# Columna "Reference" (entre la descripción y los importes): letras + muchas cifras, sin espacios.
# Ej.: FTRAN742279B213526, CHGS38468499695797. Se quita para dejar solo la descripción real.
RE_REFERENCIA = re.compile(r"[A-Za-z]{1,12}\d[A-Za-z0-9]*")
MIN_CIFRAS_REFERENCIA = 5


TOLERANCIA_COLUMNA = 3  # puntos (1/72 de pulgada) de margen para considerar "misma columna"


def separar_referencia(desc: str) -> tuple[str, str]:
    """Separa la ÚLTIMA palabra si tiene FORMA de referencia (letras + 5 o más cifras).
    'INWARD REMITTANCE FTRAN742279B213526' -> ('INWARD REMITTANCE', 'FTRAN742279B213526')
    Ojo: solo es una candidata; se quita de verdad si además está en la columna Reference."""
    partes = desc.rsplit(None, 1)
    if len(partes) == 2:
        candidata = partes[1]
        if RE_REFERENCIA.fullmatch(candidata) and sum(c.isdigit() for c in candidata) >= MIN_CIFRAS_REFERENCIA:
            return partes[0], candidata
    return desc, ""

# Las líneas de continuación del concepto van sangradas (~22 espacios). Los pies de página
# y textos legales empiezan en la columna de las fechas (~8) o mucho más a la derecha (36+).
SANGRIA_MIN, SANGRIA_MAX = 12, 32


def detectar(texto: str) -> bool:
    if "CITI" in texto.upper():
        return True
    return bool(RE_IBAN.search(texto)) and any(RE_CUENTA.match(l) for l in texto.splitlines())


def _sangria(linea: str) -> int:
    return len(linea) - len(linea.lstrip(" "))


def leer(lineas: list[str], ruta_pdf=None) -> list[Extracto]:
    cuentas: list[Extracto] = []
    ext: Extracto | None = None
    en_bloque = False
    actual: Movimiento | None = None
    previo: Decimal | None = None
    pagina = 0
    candidatas = []  # (movimiento, descripción sin referencia, referencia, página)

    for n, linea in enumerate(lineas, start=1):
        if RE_PAGINA.match(linea):
            pagina += 1
            actual = None
            continue

        m = RE_CUENTA.match(linea)
        if m:
            ext = Extracto(banco=NOMBRE, cuenta=m["num"])  # número de cuenta -> nombre del CSV
            ext.divisa = m["div"]
            cuentas.append(ext)
            en_bloque, actual, previo = True, None, None
            continue
        if not en_bloque or not linea.strip():
            continue

        m = RE_TOTAL.match(linea)
        if m:
            ext.total_retiros = leer_importe(m["ret"])
            ext.total_ingresos = leer_importe(m["dep"])
            en_bloque, actual = False, None
            continue

        m = RE_MOV.match(linea)
        if m:
            imp, saldo = abs(leer_importe(m["imp"])), leer_importe(m["saldo"])
            donde = f"Account {ext.cuenta}, line {n}"
            if previo is None:
                ext.avisos.append(f"{donde}: no previous balance to tell whether it is a withdrawal or a deposit.")
                importe = imp
            elif abs(previo + imp - saldo) <= TOLERANCIA:
                importe = imp           # depósito
            elif abs(previo - imp - saldo) <= TOLERANCIA:
                importe = -imp          # retiro
            else:
                ext.avisos.append(f"{donde}: the amount {imp} does not explain the balance change "
                                  f"({previo} -> {saldo}).")
                importe = saldo - previo
            completa = limpiar(m["desc"])
            sin_ref, ref = separar_referencia(completa)
            actual = Movimiento(m["f"], completa, importe, saldo, donde)
            if ref:
                candidatas.append((actual, sin_ref, ref, pagina))
            ext.movimientos.append(actual)
            previo = saldo
            continue

        m = RE_SALDO_INICIAL.match(linea)
        if m:
            if ext.saldo_inicial is None and not ext.movimientos:
                ext.saldo_inicial = previo = leer_importe(m["saldo"])
            else:
                ext.avisos.append(f"Account {ext.cuenta}, line {n}: row with a single amount "
                                  f"in the middle of the table, cannot interpret it.")
            actual = None
            continue

        m = RE_CIERRE.match(linea)
        if m:
            ext.saldo_final = leer_importe(m["saldo"])
            actual = None
            continue

        if actual is not None and SANGRIA_MIN <= _sangria(linea) <= SANGRIA_MAX:
            actual.descripcion = limpiar(actual.descripcion + " " + linea)

    if candidatas and ruta_pdf is not None:
        _quitar_referencias(candidatas, ruta_pdf)
    for c in cuentas:
        for mov in c.movimientos:
            mov.descripcion = recortar(mov.descripcion)
    return cuentas


def _quitar_referencias(candidatas, ruta_pdf) -> None:
    """Quita la referencia de la descripción SOLO si la palabra está en la columna Reference.

    1. Se busca en el PDF la posición horizontal de cada candidata.
    2. Las referencias de verdad están alineadas: la posición más repetida es la columna Reference.
    3. Solo se quitan las candidatas que empiezan (o acaban) en esa columna. Una palabra de la
       descripción con letras y números no está en esa columna, así que se queda.
    Si no hay al menos 2 referencias alineadas, no se quita nada (más vale no borrar)."""
    posiciones = {}  # página -> {texto: [(x0, x1), ...]}
    with abrir_pdf(ruta_pdf) as pdf:
        for n in {pag for *_, pag in candidatas}:
            if 1 <= n <= len(pdf.pages):
                pal = {}
                for w in pdf.pages[n - 1].extract_words():
                    pal.setdefault(w["text"], []).append((w["x0"], w["x1"]))
                posiciones[n] = pal

    datos = []  # (movimiento, sin_ref, x0, x1)
    for mov, sin_ref, ref, pag in candidatas:
        encontradas = posiciones.get(pag, {}).get(ref)
        if encontradas:
            x0, x1 = encontradas[0]
            datos.append((mov, sin_ref, x0, x1))
    if not datos:
        return

    # Columna = posición más repetida (alineación a la izquierda o, si no, a la derecha)
    mejor = None
    for lado in (2, 3):  # índice de x0 o x1 en la tupla
        conteo = Counter(round(d[lado] / 2) * 2 for d in datos)
        valor, veces = conteo.most_common(1)[0]
        if mejor is None or veces > mejor[2]:
            mejor = (lado, valor, veces)
    lado, columna, veces = mejor
    if veces < 2:
        return

    for mov, sin_ref, *xs in datos:
        if abs(xs[lado - 2] - columna) <= TOLERANCIA_COLUMNA:
            mov.descripcion = _sin_referencia(mov.descripcion, sin_ref)


def _sin_referencia(descripcion_actual: str, sin_ref: str) -> str:
    """La descripción puede haber crecido con líneas de continuación: se quita solo la referencia
    (que va justo después de la primera línea) y se conserva el resto."""
    partes = descripcion_actual.split()
    n = len(sin_ref.split())
    return limpiar(" ".join(partes[:n] + partes[n + 1:]))
