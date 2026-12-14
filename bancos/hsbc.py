"""Lector de extractos HSBC Hong Kong (Premier / Advance "Statement", PDF digital). Reglas, sin IA.

Estructura ("... Account Transaction History"), una tabla por cuenta:
    HKD Savings                                                        <- título (cuenta)
    Date  Transaction Details             Deposit  Withdrawal  Balance
    8 Dec B/F BALANCE                                         52,557.23
    13 Dec CREDIT CARD PAYMENT                                         <- sin importes...
          4500123412341234                           953.10   51,604.13  <- ...van en la línea siguiente
    31 Dec CREDIT INTEREST                  0.01              51,604.14
  Cuentas en divisa ("Foreign Currency Savings"): una columna más con la moneda, que solo aparece
  en la primera fila de cada moneda:
    CCY Date Transaction Details          Deposit  Withdrawal  Balance
    USD 8 Dec B/F BALANCE                                    2,677,429.23
        31 Dec CREDIT INTEREST               9.20             2,677,438.43
    EUR 8 Dec B/F BALANCE                                        0.94
  -> una cuenta (un CSV) por moneda.
- Las fechas no llevan año: se toma de la fecha del extracto ("9 January 2021"); un mes posterior
  al del extracto es del año anterior (diciembre en un extracto de enero).
- Signo: si hay saldo, el que cuadra con el saldo anterior; si no, la columna (Deposit/Withdrawal)
  según la posición del importe bajo la cabecera.
- Saldo de cierre = último saldo de la tabla (este extracto no tiene fila C/F).
- Varias operaciones el mismo día: la fecha va solo en la primera; las demás son líneas sangradas
  con importes (y quizá líneas de descripción antes). Cada operación termina en su línea de importes.
- Algunos de estos PDF no llevan espacios entre palabras ("31October2023", "B/FBALANCE"): las
  expresiones aceptan el texto pegado (y comun.texto_pagina ya intenta separarlo al extraerlo).
"""

import re
from decimal import Decimal

from .comun import TOLERANCIA, Extracto, Movimiento, leer_importe, limpiar

NOMBRE = "HSBC Hong Kong"
# Lectores creados con Claude que este lector sustituye (se dejan de usar aunque sigan en custom_readers)
SUSTITUYE = ("HSBC Hong Kong (Statement of Account)",)

MESES = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}
MESES_LARGOS = {m: i for i, m in enumerate(
    ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER",
     "OCTOBER", "NOVEMBER", "DECEMBER"], start=1)}



def _flex(palabra: str) -> str:
    """La palabra aunque el PDF la parta por el kerning ("W ithdrawal")."""
    return r"\s?".join(re.escape(c) for c in palabra)


_DEP, _WD, _BAL = _flex("Deposit"), _flex("Withdrawal"), _flex("Balance")
RE_CABECERA = re.compile(r"^(?P<pre>\s*(?:(?P<ccy>\S+)\s+)?)Date\s+Transaction\s*Details\s+" + _DEP + r"\s+"
                         + _WD + r"\s+" + _BAL + r"\s*$", re.I)
RE_FECHA_EXTRACTO = re.compile(r"^\s*(\d{1,2})\s*([A-Za-z]+?)\s*(\d{4})\s*$")
RE_FILA = re.compile(r"^\s*(?:(?P<cur>[A-Z]{3})\s+)?(?P<d>\d{1,2})\s*(?P<m>[A-Za-z]{3})(?![a-z\d])\s*(?P<resto>.*)$")
RE_IMP = re.compile(r"(?<!\S)-?[\d,]*\d\.\d{2}(?:DR)?(?!\S)")
RE_BF = re.compile(r"B/F\s*BALANCE|BALANCE\s*B/F|BROUGHT\s*FORWARD", re.I)
RE_CF = re.compile(r"C/F\s*BALANCE|BALANCE\s*C/F|CARRIED\s*FORWARD", re.I)
RE_FIN = re.compile(r"Total\s*Relationship\s*Balance|Im\s?portant\s*Notice|^\s*Time\s*Deposits?\s*$|"
                    r"^\s*Deposit\s*Currency|^\s*The\s*\S+?\s*and\s*\S+?\s*Banking",
                    re.I)
# Título del apartado "Time Deposits" (nunca se lee): en minúsculas como título, no "TIME DEPOSIT
# INTEREST" (descripción de una operación de la cuenta de ahorro, que sí cuenta)
RE_TIME_DEPOSIT = re.compile(r"^\s*(?:HKD\s*|Foreign\s*Currency\s*)?Time\s?Deposits?\s*(?:\(?\s*continued\s*\)?)?\s*$")


_RE_FIN_PLAZO = re.compile(r"Total\s*Relationship\s*Balance|Im\s?portant\s*Notice", re.I)
_RE_CABECERA_PAGINA = re.compile(r"Number|Branch|Page\s*\d|^\s*\d{1,2}\s*[A-Za-z]+\s*\d{4}\s*$|^[\s\d-]*$", re.I)


def sin_plazos(lineas: list[str]) -> list[str]:
    """Las líneas sin el apartado "Time Deposits" (3.0.3). Se aplica ANTES de dar el texto a
    cualquier lector (también a los creados con Claude), así ninguno puede meter el depósito a plazo
    en las cuentas. El apartado acaba en "Total Relationship Balance" / "Important Notice" o en la
    tabla de otra cuenta (título + cabecera "Date Transaction Details..."). Las marcas de página
    ("=====") se conservan."""
    fuera: list[str] = []
    en_plazo = False
    quitadas: list[str] = []          # líneas quitadas del apartado (la última puede ser un título)
    for linea in lineas:
        if linea.startswith("====="):
            fuera.append(linea)
            continue
        if not en_plazo:
            if RE_TIME_DEPOSIT.match(linea):
                en_plazo, quitadas = True, []
            else:
                fuera.append(linea)
            continue
        if _RE_FIN_PLAZO.search(linea):
            en_plazo = False
            fuera.append(linea)
            continue
        if RE_TIME_DEPOSIT.match(linea):
            quitadas = []
            continue
        if RE_CABECERA.match(linea):
            previas = [q for q in quitadas if q.strip()]
            t = _titulo(previas[-1]) if previas else ""
            if t and not _RE_CABECERA_PAGINA.search(t) and not re.search(r"Time\s?Deposit", t, re.I):
                en_plazo = False          # tabla de otra cuenta: su título y la cabecera se quedan
                fuera += [previas[-1], linea]
                continue
        quitadas.append(linea)
    return fuera


def detectar(texto: str) -> bool:
    return ("HSBC" in texto.upper() and RE_BF.search(texto) is not None
            and re.search(r"Date\s+Transaction\s*Details\s+" + _DEP + r"\s+" + _WD + r"\s+" + _BAL, texto, re.I)
            is not None)


def _importe(tok: str) -> Decimal:
    if tok.upper().endswith("DR"):
        return -leer_importe(tok[:-2])
    return leer_importe(tok)


def _fecha_extracto(lineas):
    for l in lineas:
        m = RE_FECHA_EXTRACTO.match(l)
        if m and m.group(2).upper() in MESES_LARGOS:
            return int(m.group(3)), MESES_LARGOS[m.group(2).upper()]
    return None, None


def _titulo(linea: str) -> str:
    t = limpiar(re.sub(r"\(?continued\)?", "", linea, flags=re.I))
    # PDF sin espacios entre palabras: "HKDSavings" -> "HKD Savings" (mismo nombre de cuenta siempre)
    t = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", t)
    return limpiar(t)


def leer(lineas: list[str], ruta_pdf=None):
    anio, mes_ext = _fecha_extracto(lineas)
    cuentas: dict[str, Extracto] = {}
    orden: list[str] = []
    titulo = ""               # cuenta de la tabla actual
    cols = None               # posición (fin) de las columnas Deposit, Withdrawal, Balance
    sangria = 0               # columna donde empieza "Date": la descripción continúa más a la derecha
    con_moneda = False        # tabla de divisas (columna CCY)
    moneda = ""
    pendiente = None          # fila con fecha cuyos importes van en una línea posterior
    ultimo = None             # último movimiento (para añadir líneas de descripción)
    ultima_fila = None        # fecha y moneda de la última fila con fecha (varias operaciones por fecha)
    suelto: list[str] = []    # líneas sin fecha ni importes tras una operación cerrada
    previa = ""
    en_plazo = False          # dentro del apartado Time Deposits (no cuenta nunca)
    pagina = 0
    avisos: list[str] = []
    if anio is None:
        avisos.append("Statement date (year) not found.")

    def cuenta_actual() -> Extracto:
        nombre = f"{titulo} {moneda}".strip() if con_moneda else titulo
        if nombre not in cuentas:
            cuentas[nombre] = Extracto(banco=NOMBRE, cuenta=nombre or "Account")
            orden.append(nombre)
        return cuentas[nombre]

    def fecha(d: int, mes_txt: str) -> str:
        mes = MESES.get(mes_txt.upper())
        if mes is None or anio is None:
            return f"{d:02d}/{mes_txt}/????"
        y = anio - 1 if (mes_ext and mes > mes_ext) else anio
        return f"{d:02d}/{mes:02d}/{y}"

    def soltar():
        """Líneas sueltas que no acabaron en una operación: son descripción de la anterior."""
        nonlocal suelto
        if suelto and ultimo is not None:
            ultimo.descripcion = limpiar(ultimo.descripcion + " " + " ".join(suelto))
        suelto = []

    def cerrar(fila, importes, donde):
        """fila = (fecha, descripción, moneda); importes = [(token, fin de columna)]."""
        ext = cuenta_actual()
        dep = ret = saldo = None
        for tok, fin in importes:
            dist = [abs(fin - c) for c in cols]
            k = dist.index(min(dist))
            valor = _importe(tok)
            if k == 0:
                dep = valor
            elif k == 1:
                ret = valor
            else:
                saldo = valor
        if len(importes) >= 2:
            # importe + saldo: el último número es siempre el saldo (aunque las columnas se muevan)
            tok, fin = importes[0]
            dist = [abs(fin - c) for c in cols[:2]]
            dep, ret = (_importe(tok), None) if dist[0] <= dist[1] else (None, _importe(tok))
            saldo = _importe(importes[-1][0])
        if len(importes) == 1 and saldo is None and RE_BF.search(fila[1]):
            saldo, dep, ret = (dep if dep is not None else ret), None, None
        if RE_BF.search(fila[1]):
            if saldo is None:
                ext.avisos.append(f"{donde}: B/F BALANCE without amount.")
                return None
            if not ext.movimientos and ext.saldo_inicial is None:
                ext.saldo_inicial = saldo
            ext.saldo_final = saldo
            return None
        if RE_CF.search(fila[1]):
            if saldo is not None:
                ext.saldo_final = saldo
            return None
        importe = dep if dep is not None else (-ret if ret is not None else None)
        if importe is None:
            ext.avisos.append(f"{donde}: transaction without amount ({fila[1]}).")
            return None
        importe = abs(importe) if dep is not None else -abs(importe)
        previo = ext.saldo_inicial            # saldo antes de esta fila (el calculado si no lo da)
        for m in ext.movimientos:
            previo = m.saldo if m.saldo is not None else (None if previo is None else previo + m.importe)
        if saldo is not None and previo is not None:
            # el signo que cuadra con el saldo (por si la columna se ha leído desplazada)
            if abs(previo + importe - saldo) > TOLERANCIA and abs(previo - importe - saldo) <= TOLERANCIA:
                importe = -importe
        if saldo is None and previo is not None:
            saldo = None          # el banco no da saldo en esa fila: no se inventa
        mov = Movimiento(fila[0], limpiar(fila[1]), importe, saldo, donde)
        ext.movimientos.append(mov)
        if saldo is not None:
            ext.saldo_final = saldo
        return mov

    for n, linea in enumerate(lineas, start=1):
        if linea.startswith("====="):
            mp = re.search(r"(\d+)", linea)
            pagina = int(mp.group(1)) if mp else pagina + 1
            soltar()
            ultimo, cols, ultima_fila = None, None, None
            continue
        if not linea.strip():
            soltar()
            ultimo = None
            continue
        donde = f"Page {pagina}, line {n}"
        if RE_TIME_DEPOSIT.match(linea):
            # apartado Time Deposits: no se lee nada hasta la tabla de otra cuenta
            soltar()
            en_plazo, cols, pendiente, ultimo, ultima_fila = True, None, None, None, None
            previa = linea
            continue
        mh = RE_CABECERA.match(linea)
        if mh:
            con_moneda = bool(mh.group("ccy")) and mh.group("ccy").lower() != "date"
            t = _titulo(previa)
            nuevo = (t and not re.search(r"\d{3,}|Page\s+\d|Number|Branch", t, re.I)
                     and not re.search(r"Time\s?Deposit", t, re.I))
            if en_plazo and not nuevo:
                previa = linea          # tabla del apartado Time Deposits (sigue en otra página)
                continue
            en_plazo = False
            if nuevo:
                titulo = t
            fin = lambda palabra: re.search(palabra, linea, re.I).end()  # noqa: E731
            cols = (fin(_DEP), fin(_WD), fin(_BAL))
            sangria = len(mh.group("pre"))
            soltar()
            moneda, pendiente, ultimo, ultima_fila = "", None, None, None
            previa = linea
            continue
        previa = linea
        if cols is None:
            continue
        if RE_FIN.search(linea):
            soltar()
            cols, pendiente, ultimo, ultima_fila = None, None, None, None
            continue

        encontrados = [m for m in RE_IMP.finditer(linea) if m.start() > cols[0] - 25]
        importes = [(m.group(), m.end()) for m in encontrados]
        texto = linea[:encontrados[0].start()] if encontrados else linea

        mf = RE_FILA.match(texto)
        if mf and mf.group("m").upper() in MESES and (mf.group("cur") is None or con_moneda):
            if pendiente:
                avisos.append(f"{pendiente[3]}: transaction without amount ({pendiente[1]}).")
            soltar()
            if mf.group("cur"):
                moneda = mf.group("cur")
            fila = (fecha(int(mf.group("d")), mf.group("m")), mf.group("resto"), moneda, donde)
            ultima_fila = fila
            if importes:
                ultimo = cerrar(fila, importes, donde)
                pendiente = None
            else:
                pendiente, ultimo = fila, None
            continue

        if pendiente:                       # descripción + importes de la fila pendiente
            fila = (pendiente[0], pendiente[1] + " " + texto, pendiente[2], pendiente[3])
            if importes:
                ultimo = cerrar(fila, importes, pendiente[3])
                pendiente = None
            else:
                pendiente = fila
            continue
        sangrada = len(linea) - len(linea.lstrip()) > sangria + 2
        if importes and ultima_fila and sangrada:
            # otra operación del mismo día: la fecha solo aparece en la primera ("5Oct ... / ... 55,000.00")
            fila = (ultima_fila[0], " ".join(suelto + [texto]), ultima_fila[2], donde)
            suelto = []
            ultimo = cerrar(fila, importes, donde)
            continue
        if ultimo is not None and not importes and sangrada:
            suelto.append(linea.strip())    # ¿descripción de la operación siguiente o de la anterior?

    resultado = []
    for nombre in orden:
        ext = cuentas[nombre]
        ext.avisos = avisos + ext.avisos if ext.movimientos else ext.avisos
        resultado.append(ext)
    if not resultado:
        e = Extracto(banco=NOMBRE)
        e.avisos.append("No account tables found.")
        return [e]
    return resultado
