"""Lector de extractos HSBC Emiratos (HSBC Bank Middle East, Premier / Private Banking). Reglas, sin IA.

Suelen ser PDF ESCANEADOS: el texto sale del OCR de macOS (bancos/ocr.py, 3.1.1), con las columnas
colocadas por posición. Por eso el lector acepta los fallos típicos del OCR (espacios de más o de
menos, "0ct" en vez de "Oct", basura tras los números) y se apoya en los saldos para el signo.

Estructura ("Details of Your Accounts"), una tabla por cuenta y divisa:
    GLOBAL MONEY ACCOUNT     061-123456-001 IBAN - AE...          <- título: nombre + número
    Date    Transaction Details             Deposits Withdrawals   Balance
                                                                  (DR=Debit)
                                                                   AED              <- divisa
  28Sep2026 BALANCE BROUGHT FORWARD                              6,285,635.03
   30Oct2026 PAYMENT BY 061-123456-001                                              <- fecha + descripción
            TO 1234 5678 9012 3456                                                  <- más descripción...
            REF ABCD-03455                              16,823.16 6,268,811.87      <- ...y los importes
            CLOSING BALANCE                                      6,268,811.87
            Transaction Summary               0.00      16,823.16                   <- totales (se comprueban)
- Cada operación termina en su línea de importes (importe + saldo, o solo importe).
- Varias operaciones el mismo día sin repetir la fecha: líneas sin fecha que acaban en importes.
- Signo: si hay saldo, el que cuadra con el saldo anterior; si no, la columna (Deposits /
  Withdrawals) según la posición del importe bajo la cabecera.
- Saldos con "DR" = negativos (descubierto).
- La tabla sigue en la página siguiente con la misma cuenta si no aparece un título nuevo.
- El resumen de la primera página (Summary of Your Portfolio) y las tarjetas no se leen: las tarjetas
  tienen su propio extracto.
"""

import re
from decimal import Decimal
from itertools import combinations

from .comun import TOLERANCIA, Extracto, Movimiento, leer_importe, limpiar

NOMBRE = "HSBC UAE"

MESES = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}
DIVISAS = {"AED", "USD", "EUR", "GBP", "CHF", "JPY", "CNY", "AUD", "CAD", "BHD", "KWD", "OMR", "QAR",
           "SAR", "INR", "HKD", "SGD", "NZD", "SEK", "NOK", "DKK", "ZAR"}

RE_CABECERA = re.compile(r"^(?P<pre>\s*)Date\s+Transaction\s*Details\s+Deposits?\s+Withdrawals?\s+Balance\b", re.I)
# Título de la tabla de una cuenta: nombre (acaba en ACCOUNT) + número 123-123456-123
RE_TITULO = re.compile(r"^\s*(?P<nombre>[A-Za-z][A-Za-z &'/.-]*?\bACCOUNT)\s+(?P<num>\d{3}\s?-\s?\d{6}\s?-\s?\d{3})\b",
                       re.I)
# Fecha de una fila: 28Sep2026 / 28 Sep 2026 / 300ct2026 (OCR: cero en vez de O)
RE_FECHA = re.compile(r"^\s*(?P<d>\d{1,2})\s?(?P<m>[A-Za-z0]{3})\s?(?P<y>(?:19|20)\d{2})(?!\d)\s*(?P<resto>.*)$")
# Importe: 1,234.56 / 0.000 / con DR-CR. También 1,234 (el OCR a veces se come los decimales).
RE_IMP = re.compile(r"(?<![\w.,-])-?\d{1,3}(?:(?:,\d{3})*\.\d{2,3}|(?:,\d{3})+)(?:\s?(?:DR|CR))?(?![\d,]|\.\d)")
RE_BF = re.compile(r"BALANCE\s*BROUGHT\s*FORWARD|B\s*/\s*F\s*BALANCE|OPENING\s*BALANCE", re.I)
RE_CIERRE = re.compile(r"CLOSING\s*BALANCE|BALANCE\s*CARRIED\s*FORWARD|C\s*/\s*F\s*BALANCE", re.I)
RE_RESUMEN = re.compile(r"Transaction\s*Summary", re.I)
# Final de la tabla en la página (pie, avisos, otros apartados)
RE_FIN = re.compile(r"P\.\s*O\.\s*Box|P\.\s*O\.\s*X{3}|system\s+generated|x{4,}\s+generated|Transaction\s*Count|"
                    r"Transaction\s*X{5}|Important\s*Notice|Details\s+of\s+(?:your|xxxx)\s+(?:credit|card)", re.I)
RE_SOLO_DIVISA = re.compile(r"^\s*\(?\s*([A-Z]{3})\s*\)?\s*$")


def detectar(texto: str) -> bool:
    t = texto.upper()
    return ("HSBC" in t and re.search(r"BROUGHT\s*FORWARD", t) is not None
            and re.search(r"DEPOSITS\s+WITHDRAWALS\s+BALANCE", t) is not None)


def _importe(tok: str) -> Decimal:
    t = tok.upper().replace(" ", "")
    if t.endswith("DR"):
        return -leer_importe(t[:-2])
    if t.endswith("CR"):
        return leer_importe(t[:-2])
    return leer_importe(t)


def _fecha(m) -> str | None:
    mes = MESES.get(m.group("m").upper().replace("0", "O"))
    if mes is None:
        return None
    return f"{int(m.group('d')):02d}/{mes:02d}/{m.group('y')}"


def _cuadrar(ext: Extracto, dudosos: set[int]) -> None:
    """Corrige signos con los saldos. Entre dos saldos conocidos, si las operaciones no cuadran y
    cambiar el signo de una (o de dos) las hace cuadrar, se cambia: el OCR puede mover un importe de
    columna, sobre todo el de las operaciones sin saldo de un día con varias. Si nada cuadra, no se
    toca y comprobar() avisa."""
    def resolver(tramo, previo, objetivo):
        if previo is None or objetivo is None or not tramo:
            return
        dif = objetivo - (previo + sum(m.importe for m in tramo))
        if abs(dif) <= TOLERANCIA:
            return
        # primero los importes que estaban bajo Balance, luego los sin saldo, por último el del saldo
        orden = sorted(tramo, key=lambda m: (id(m) not in dudosos, m.saldo is not None))
        for m in orden:
            if abs(dif + 2 * m.importe) <= TOLERANCIA:
                m.importe = -m.importe
                return
        for a, b in combinations(orden, 2):
            if abs(dif + 2 * (a.importe + b.importe)) <= TOLERANCIA:
                a.importe, b.importe = -a.importe, -b.importe
                return

    previo, tramo = ext.saldo_inicial, []
    for m in ext.movimientos:
        tramo.append(m)
        if m.saldo is not None:
            resolver(tramo, previo, m.saldo)
            previo, tramo = m.saldo, []
    resolver(tramo, previo, ext.saldo_final)


def leer(lineas: list[str], ruta_pdf=None):
    cuentas: dict[str, Extracto] = {}
    orden: list[str] = []
    nombre, numero, divisa = "", "", ""
    nota_divisa = ""          # "only AED transactions on your ... Account"
    cols = None               # fin de las columnas Deposits, Withdrawals, Balance (None = fuera de tabla)
    pendiente = None          # [fecha, descripción, donde] de una operación sin importes todavía
    suelto: list[str] = []    # líneas sin fecha ni importes tras una operación cerrada
    ultimo = None             # último movimiento (para el resto de la descripción)
    ultima_fecha = None
    buscar_divisa = 0         # líneas tras la cabecera donde puede venir la divisa ("AED")
    pagina = 0
    dudosos: set[int] = set()  # movimientos cuyo importe estaba bajo Balance (signo por los saldos)

    def cuenta() -> Extracto:
        div = divisa or nota_divisa or "AED"
        base = limpiar(nombre).title() if nombre and not re.fullmatch(r"[X\s]+ACCOUNT", nombre, re.I) else ""
        clave = f"{base or numero or 'Account'} {div}".strip()
        if clave not in cuentas:
            ext = Extracto(banco=NOMBRE, cuenta=clave)
            ext.divisa = div
            cuentas[clave] = ext
            orden.append(clave)
        return cuentas[clave]

    def soltar():
        nonlocal suelto
        if suelto and ultimo is not None:
            ultimo.descripcion = limpiar(ultimo.descripcion + " " + " ".join(suelto))
        suelto = []

    def columna(fin: int) -> int:
        dist = [abs(fin - c) for c in cols]
        return dist.index(min(dist))

    def cerrar(fecha, texto, importes, donde, textos=()):
        """Cierra una operación con sus importes [(token, fin)]. Devuelve el último movimiento (o None).
        Una línea con 3+ importes son varias operaciones del mismo día que el OCR ha puesto en la misma
        línea: todas menos la última cifra son importes y la última es el saldo (textos = el texto entre
        ellos). El signo sale de la columna; al final se corrige con los saldos (_cuadrar)."""
        ext = cuenta()
        saldo = None
        ops = importes
        if len(importes) >= 2:
            saldo = _importe(importes[-1][0])
            ops = importes[:-1]
        elif columna(importes[0][1]) == 2:
            # Una sola cifra bajo Balance: o es un importe que el OCR ha desplazado a la derecha (lo normal
            # en la operación sin saldo de un día con varias) o un saldo sin importe (si repite el saldo).
            previo = ext.saldo_inicial
            for m in ext.movimientos:
                previo = m.saldo if m.saldo is not None else (None if previo is None else previo + m.importe)
            if previo is not None and abs(_importe(importes[0][0]) - previo) <= TOLERANCIA:
                ext.avisos.append(f"{donde}: transaction without amount ({limpiar(texto)}).")
                return None
        mov = None
        for i, (tok, fin) in enumerate(ops):
            k = columna(fin)
            importe = abs(_importe(tok)) if k == 0 else -abs(_importe(tok))
            desc = texto if i == 0 else (textos[i - 1] if i - 1 < len(textos) else "")
            mov = Movimiento(fecha, limpiar(desc) or "No description", importe,
                             saldo if i == len(ops) - 1 else None, donde)
            if k == 2:
                dudosos.add(id(mov))
            ext.movimientos.append(mov)
        return mov

    for n, linea in enumerate(lineas, start=1):
        linea = str(linea).rstrip()
        if linea.startswith("====="):
            mp = re.search(r"(\d+)", linea)
            pagina = int(mp.group(1)) if mp else pagina + 1
            soltar()
            cols, pendiente, ultimo, buscar_divisa = None, None, None, 0
            continue
        donde = f"Page {pagina}, line {n}"
        mn = re.search(r"only\s+([A-Z]{3})\s+transactions", linea, re.I)
        if mn and mn.group(1).upper() in DIVISAS:
            nota_divisa = mn.group(1).upper()
        mt = RE_TITULO.match(linea)
        if mt:
            soltar()
            nuevo = re.sub(r"\s", "", mt.group("num"))
            if nuevo != numero:           # el título se repite al seguir la tabla en otra página
                ultima_fecha = None
            nombre, numero = limpiar(mt.group("nombre")), nuevo
            divisa, cols, pendiente, ultimo = "", None, None, None
            continue
        mh = RE_CABECERA.match(linea)
        if mh:
            soltar()
            fin = lambda p: re.search(p, linea, re.I).end()  # noqa: E731
            cols = (fin(r"Deposits?"), fin(r"Withdrawals?"), fin(r"Balance"))
            pendiente, ultimo, buscar_divisa = None, None, 4
            continue
        if cols is None or not linea.strip():
            continue
        if buscar_divisa:
            buscar_divisa -= 1
            md = RE_SOLO_DIVISA.match(linea)
            if md and md.group(1) in DIVISAS:
                if divisa and divisa != md.group(1):
                    soltar()
                    ultimo = None
                divisa = md.group(1)
                continue
            if re.match(r"^\s*\(?\s*DR\s*=\s*Debit\s*\)?\s*$", linea, re.I):
                continue
        if RE_FIN.search(linea):
            soltar()
            if pendiente:
                cuenta().avisos.append(f"{pendiente[2]}: transaction without amount ({limpiar(pendiente[1])}).")
            cols, pendiente, ultimo = None, None, None
            continue

        encontrados = [m for m in RE_IMP.finditer(linea) if m.start() > cols[0] - 30]
        importes = [(m.group(), m.end()) for m in encontrados]
        texto = linea[:encontrados[0].start()] if encontrados else linea
        entre = [linea[a.end():b.start()].strip() for a, b in zip(encontrados, encontrados[1:])]

        if RE_RESUMEN.search(texto):
            if len(importes) >= 2:
                ext = cuenta()
                ext.total_ingresos, ext.total_retiros = abs(_importe(importes[0][0])), abs(_importe(importes[1][0]))
            soltar()
            cols, pendiente, ultimo = None, None, None
            continue

        mf = RE_FECHA.match(texto)
        fecha = _fecha(mf) if mf else None
        if fecha:
            soltar()
            if pendiente:
                cuenta().avisos.append(f"{pendiente[2]}: transaction without amount ({limpiar(pendiente[1])}).")
            ultima_fecha = fecha
            texto = mf.group("resto")
            if RE_BF.search(texto):
                if importes:
                    ext = cuenta()
                    saldo = _importe(importes[-1][0])
                    if not ext.movimientos and ext.saldo_inicial is None:
                        ext.saldo_inicial = saldo
                pendiente, ultimo = None, None
                continue
            if importes:
                ultimo, pendiente = cerrar(fecha, texto, importes, donde, entre), None
            else:
                pendiente, ultimo = [fecha, texto, donde], None
            continue

        if RE_CIERRE.search(texto):
            soltar()
            if importes:
                cuenta().saldo_final = _importe(importes[-1][0])
            pendiente, ultimo = None, None
            continue
        if RE_BF.search(texto):          # saldo inicial sin fecha
            if importes:
                ext = cuenta()
                if not ext.movimientos and ext.saldo_inicial is None:
                    ext.saldo_inicial = _importe(importes[-1][0])
            continue

        if pendiente:                     # descripción (y quizá importes) de la operación abierta
            pendiente[1] = f"{pendiente[1]} {texto.strip()}"
            if importes:
                ultimo = cerrar(pendiente[0], pendiente[1], importes, pendiente[2], entre)
                pendiente = None
            continue
        if importes and ultima_fecha:     # otra operación del mismo día (sin repetir la fecha)
            ultimo = cerrar(ultima_fecha, " ".join(suelto + [texto.strip()]), importes, donde, entre)
            suelto = []
            continue
        if importes:                      # importes sin ninguna fecha antes: no se pierden en silencio
            cuenta().avisos.append(f"{donde}: transaction without date ({limpiar(texto)}).")
            continue
        if ultimo is not None and re.search(r"[A-Za-z0-9]", texto):
            suelto.append(texto.strip())

    soltar()
    resultado = []
    for clave in orden:
        ext = cuentas[clave]
        _cuadrar(ext, dudosos)
        if ext.saldo_final is None and ext.movimientos and ext.movimientos[-1].saldo is not None:
            ext.saldo_final = ext.movimientos[-1].saldo
        resultado.append(ext)
    if not resultado:
        e = Extracto(banco=NOMBRE)
        e.avisos.append("No account tables found (Details of Your Accounts).")
        return [e]
    return resultado
