"""Lector de extractos Standard Chartered (cuentas en USD, "Statement of Account").

Particularidades:
- Cada página suele ser un extracto distinto (con su "BALANCE BROUGHT FORWARD"), y en un mismo
  PDF puede haber varias cuentas -> un CSV por número de cuenta (NOMBRE_<cuenta>.csv), con los
  extractos ordenados por fecha.
- Tabla: Date | Description | Withdrawal | Deposit | Balance
- La fecha (05NOV22) solo aparece en el primer movimiento de cada día.
- Un movimiento ocupa varias líneas; el importe va en la última. A veces hay líneas de
  referencia después del importe (empiezan o acaban con "/").
- El SALDO solo aparece al final de cada día -> el signo NO se puede sacar del saldo:
  se mira la POSICIÓN del importe en la página (columna Withdrawal o Deposit).
  Después se comprueba que el saldo calculado coincide con el saldo de cada día.
- El PDF es un escaneo con texto OCR: se corrigen errores típicos (0CT -> OCT, BAlANCE...).
"""

import re
from datetime import datetime
from decimal import Decimal
from statistics import median

import pdfplumber

from .comun import TOLERANCIA, Extracto, Movimiento, leer_importe, limpiar
from .comun import abrir_pdf

NOMBRE = "Standard Chartered"

RE_CABECERA = re.compile(r"Date\s+Description\s+Withdrawal\s+Deposit\s+Balance", re.I)
RE_IMPORTE = re.compile(r"\d{1,3}(?:,\d{3})*\.\d{2}")
RE_FECHA = re.compile(r"([0-9OIDSBZGL]{2})([A-Z0-9]{3})([0-9OIDSBZGL]{2})")
RE_SALDO_ARRASTRADO = re.compile(r"BROUGHT|FORWARD|B/F|CLOSING", re.I)
RE_PIE = re.compile(r"^\S+\s+For\s+\S+$", re.I)  # pie de página tipo "Xxxx For Xxxx"
MESES = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}
OCR_LETRAS = str.maketrans({"0": "O", "1": "I", "5": "S", "8": "B", "6": "G", "2": "Z"})
OCR_CIFRAS = str.maketrans({"O": "0", "o": "0", "D": "0", "I": "1", "l": "1", "i": "1", "S": "5",
                            "s": "5", "B": "8", "Z": "2", "G": "6"})
RE_IMPORTE_OCR = re.compile(r"[0-9OoDIliSsBZG,]*[0-9OoDIliSsBZG]\.[0-9OoDIliSsBZG]{2}")
# Importe tan mal leído por el OCR que no se puede corregir (p.ej. 'SB.SO'): forma de importe
# pero con letras cualesquiera. Solo se usa para deducir el importe a partir del saldo.
RE_IMPORTE_ILEGIBLE = re.compile(r"[0-9A-Za-z,]*[0-9A-Za-z]\.[0-9A-Za-z]{2}")


# ----------------------------------------------------------------------------- utilidades

def detectar(texto: str) -> bool:
    t = texto.upper()
    return bool(RE_CABECERA.search(texto)) and ("ACCOUNT NUMBER" in t or "STANDARD CHARTERED" in t)


def _limpio(texto: str) -> str:
    return texto.strip("~!|'\"`•.,;:")


def _fecha(token: str) -> str | None:
    """'05NOV22' -> '05/11/2022'. Corrige errores de OCR en el mes (0CT -> OCT)."""
    m = RE_FECHA.fullmatch(_limpio(token).upper())
    if not m:
        return None
    mes = MESES.get(m.group(2).translate(OCR_LETRAS))
    if mes is None:
        return None
    dia, anio = (g.replace("L", "1").translate(OCR_CIFRAS) for g in (m.group(1), m.group(3)))
    if not (dia.isdigit() and anio.isdigit()):
        return None
    # Si el día no existe (error de OCR) se devuelve igualmente: la comprobación final lo
    # marcará como fecha no válida en vez de mezclarlo con la descripción.
    return f"{dia}/{mes:02d}/20{anio}"


def _importe_ocr(token: str) -> str | None:
    """Devuelve el importe normalizado ('1,234.56') o None. Corrige letras del OCR (O->0, l->1...)."""
    t = _limpio(token)
    if RE_IMPORTE.fullmatch(t):
        return t
    if RE_IMPORTE_OCR.fullmatch(t) and sum(c.isdigit() for c in t) >= 1:
        arreglado = t.translate(OCR_CIFRAS)
        if RE_IMPORTE.fullmatch(arreglado):
            return arreglado
    return None


def _encaja(token: str, valor: Decimal) -> bool:
    """¿El importe deducido 'valor' puede ser lo que el OCR leyó mal como 'token'?
    Misma longitud y las cifras que sí se leyeron coinciden ('5B.SO' encaja con 58.50)."""
    leido = _limpio(token).replace(",", "")
    esperado = f"{abs(valor):.2f}"
    return (len(leido) == len(esperado)
            and all(a == b for a, b in zip(leido, esperado) if a.isdigit() or a == "."))


def _es_referencia(texto: str) -> bool:
    """Línea que empieza con una referencia de operación (FT2312345678901, EL1234...)."""
    primera = _limpio(texto.split()[0]) if texto.split() else ""
    return (bool(re.fullmatch(r"[A-Za-z]{1,4}[A-Za-z0-9]{8,}", primera))
            and sum(c.isdigit() for c in primera) >= 8)


def _es_cola(texto: str) -> bool:
    """Línea que es continuación del movimiento ANTERIOR (referencias tipo /XXX/123/ ...)."""
    t = texto.strip()
    return t.startswith("/") or t.endswith("/")


# ------------------------------------------------------------- palabras con su posición

def _agrupar_lineas(palabras: list[dict]) -> list[list[dict]]:
    """Agrupa las palabras en líneas según su altura en la página."""
    lineas: list[list[dict]] = []
    for w in sorted(palabras, key=lambda w: (round(w["top"]), w["x0"])):
        if lineas and abs(lineas[-1][0]["top"] - w["top"]) <= 3:
            lineas[-1].append(w)
        else:
            lineas.append([w])
    return [sorted(l, key=lambda w: w["x0"]) for l in lineas]


def _paginas_desde_pdf(ruta_pdf) -> list[list[list[dict]]]:
    with abrir_pdf(ruta_pdf) as pdf:
        return [_agrupar_lineas(p.extract_words()) for p in pdf.pages]


def _paginas_desde_texto(lineas_texto: list[str]) -> list[list[list[dict]]]:
    """Para pruebas sin PDF: convierte el texto (layout) en palabras con posición aproximada."""
    paginas, actual = [], None
    for i, linea in enumerate(lineas_texto):
        if linea.startswith("===== PÁGINA"):
            actual = []
            paginas.append(actual)
            continue
        if actual is None:
            continue
        palabras = [{"text": m.group(0), "x0": m.start() * 5.0, "x1": m.end() * 5.0, "top": i * 10.0}
                    for m in re.finditer(r"\S+", linea)]
        if palabras:
            actual.append(palabras)
    return paginas


# ----------------------------------------------------------------------- una página

def _leer_pagina(lineas: list[list[dict]], n: int) -> dict:
    """Devuelve {cuenta, divisa, fecha_inicial, saldo_inicial, movimientos, controles, avisos}."""
    res = {"cuenta": None, "divisa": "", "fecha_inicial": None, "saldo_inicial": None,
           "movimientos": [], "controles": [], "avisos": []}

    # Cabecera de la página: número de cuenta y divisa
    for l in lineas:
        textos = [w["text"] for w in l]
        sup = [t.upper() for t in textos]
        for i in range(len(sup) - 1):
            if sup[i] == "ACCOUNT" and sup[i + 1] == "NUMBER" and res["cuenta"] is None:
                digitos = ""
                for t in textos[i + 2:]:
                    if not re.fullmatch(r"\d+", t):
                        break
                    digitos += t
                res["cuenta"] = digitos or None
            if sup[i] == "CURRENCY" and not res["divisa"]:
                res["divisa"] = " ".join(textos[i + 1:i + 3])

    # Cabecera de la tabla: posición de las columnas
    inicio = None
    for i, l in enumerate(lineas):
        sup = {w["text"].upper(): w for w in l}
        if "DESCRIPTION" in sup and "BALANCE" in sup and ("WITHDRAWAL" in sup or "DEPOSIT" in sup):
            col = {k: sup[k]["x1"] for k in ("WITHDRAWAL", "DEPOSIT", "BALANCE") if k in sup}
            inicio = i + 1
            break
    if inicio is None:
        return res
    if len(col) < 3:
        res["avisos"].append(f"Page {n}: cannot find the Withdrawal/Deposit/Balance columns.")
        return res

    # Un número a la izquierda de la columna Withdrawal es parte de la descripción
    # (p.ej. "EUR 2.63" o "AED 652.89" en los pagos con tarjeta), no un importe.
    limite_descripcion = col["WITHDRAWAL"] - 0.6 * (col["DEPOSIT"] - col["WITHDRAWAL"])

    def columna(w, opciones):
        return min(opciones, key=lambda k: abs(w["x1"] - col[k]))

    tabla = lineas[inicio:]
    saltos = [b[0]["top"] - a[0]["top"] for a, b in zip(tabla, tabla[1:])]
    salto_normal = median(saltos) if saltos else 10
    limite = max(3 * salto_normal, 25)

    dia = None
    abierto = None        # movimiento empezado al que aún no le ha llegado el importe
    ultimo = None         # último movimiento cerrado (para líneas de cola)
    pendiente: list[str] = []  # líneas sin importe tras un movimiento cerrado
    empezado = False
    top_anterior = None

    def cerrar_pendiente():
        nonlocal pendiente
        if pendiente and ultimo is not None:
            ultimo.descripcion = limpiar(ultimo.descripcion + " " + " ".join(pendiente))
        pendiente = []

    # Movimientos cuyo importe el OCR leyó tan mal que no se puede corregir (p.ej. 'SB.SO').
    # Se deducen con el siguiente saldo del banco: (posición, palabra, columna).
    dudosos: list[tuple[int, str, str]] = []
    res["deducidos"] = []

    def anadir_control(saldo):
        """Guarda un saldo de control (tras los movimientos leídos hasta ahora). Si desde el
        control anterior hay UN importe ilegible, lo deduce de la diferencia de saldos."""
        nonlocal dudosos
        hasta = len(res["movimientos"])
        desde, base = res["controles"][-1] if res["controles"] else (0, res["saldo_inicial"])
        aqui = [d for d in dudosos if desde <= d[0] < hasta]
        if aqui:
            dudosos = [d for d in dudosos if d not in aqui]
            m = res["movimientos"][aqui[0][0]]
            if len(aqui) > 1 or base is None:
                for i, palabra, _ in aqui:
                    res["avisos"].append(f"{res['movimientos'][i].donde}: cannot read the amount "
                                         f"'{palabra}' (OCR) of '{res['movimientos'][i].descripcion}'.")
            else:
                i, palabra, columna_ = aqui[0]
                valor = saldo - base - sum((x.importe for x in res["movimientos"][desde:hasta]),
                                           Decimal("0"))
                signo_ok = (valor < 0) == (columna_ == "WITHDRAWAL") and valor != 0
                if signo_ok and _encaja(palabra, valor):
                    m.importe = valor
                    res["deducidos"].append(f"{m.donde}: unreadable amount '{palabra}' -> {valor} "
                                            f"(deduced from the balance).")
                else:
                    res["avisos"].append(
                        f"{m.donde}: cannot read the amount '{palabra}' (OCR) of "
                        f"'{m.descripcion}'; from the balances it would be {valor} in the "
                        f"{'Withdrawal' if valor < 0 else 'Deposit'} column, but it does not fit what was read.")
        res["controles"].append((hasta, saldo))

    for l in tabla:
        top = l[0]["top"]
        if empezado and top_anterior is not None and top - top_anterior > limite:
            break  # gran hueco: se acabó la tabla (empiezan los textos legales del pie)
        top_anterior = top

        if RE_PIE.match(" ".join(w["text"] for w in l)):
            break  # pie de página: se acabó la tabla
        fecha = _fecha(l[0]["text"])
        resto = l[1:] if fecha else l
        importes = [w for w in resto
                    if _importe_ocr(w["text"]) and w["x1"] >= limite_descripcion]
        ilegibles = [w for w in resto
                     if w not in importes and w["x1"] >= limite_descripcion
                     and RE_IMPORTE_ILEGIBLE.fullmatch(_limpio(w["text"]))
                     and columna(w, ("WITHDRAWAL", "DEPOSIT", "BALANCE")) != "BALANCE"]
        texto = limpiar(" ".join(w["text"] for w in resto if w not in importes + ilegibles))

        mov_imp, saldo_w = None, None
        es_arrastre = bool(RE_SALDO_ARRASTRADO.search(texto))
        if es_arrastre and len(importes) == 1:
            saldo_w = importes[0]  # BALANCE BROUGHT FORWARD: su único importe es el saldo
        elif len(importes) >= 2:
            saldo_w = importes[-1]
            mov_imp = importes[-2]
        elif len(importes) == 1:
            if columna(importes[0], ("WITHDRAWAL", "DEPOSIT", "BALANCE")) == "BALANCE":
                saldo_w = importes[0]
            else:
                mov_imp = importes[0]
        saldo = leer_importe(_importe_ocr(saldo_w["text"])) if saldo_w else None
        ilegible = ilegibles[-1] if mov_imp is None and ilegibles else None

        # Saldo arrastrado (inicial) o de control
        if es_arrastre and mov_imp is None and saldo is not None:
            empezado = True
            cerrar_pendiente()
            if abierto is not None:
                res["avisos"].append(f"Page {n}: transaction without amount: '{abierto.descripcion}'.")
                abierto = None
            if res["saldo_inicial"] is None and not res["movimientos"]:
                res["saldo_inicial"], res["fecha_inicial"] = saldo, fecha or dia
            else:
                anadir_control(saldo)
            dia = fecha or dia
            ultimo = None
            continue
        if not empezado and not fecha:
            continue
        empezado = True

        if fecha:
            cerrar_pendiente()
            if abierto is not None:
                res["avisos"].append(f"Page {n}: transaction without amount: '{abierto.descripcion}'.")
            dia = fecha
            abierto = Movimiento(fecha, texto, Decimal("0"), None, f"Page {n} ({fecha})")
        elif abierto is not None:
            abierto.descripcion = limpiar(abierto.descripcion + " " + texto)
        elif mov_imp is not None or ilegible is not None:
            # Empieza un movimiento nuevo del mismo día: las líneas pendientes se reparten entre
            # la cola del anterior y el principio de este.
            corte = next((i for i, t in enumerate(pendiente) if _es_referencia(t)), None)
            if corte is None:
                corte = 0
                while corte < len(pendiente) and _es_cola(pendiente[corte]):
                    corte += 1
            cola, cabeza = pendiente[:corte], pendiente[corte:]
            pendiente = cola
            cerrar_pendiente()
            abierto = Movimiento(dia or "", limpiar(" ".join(cabeza + [texto])), Decimal("0"), None,
                                 f"Page {n} ({dia})")
        elif texto:
            pendiente.append(texto)

        if mov_imp is not None:
            if abierto is None:
                res["avisos"].append(f"Page {n}: amount without transaction ({mov_imp['text']}).")
                continue
            valor = leer_importe(_importe_ocr(mov_imp["text"]))
            es_retiro = columna(mov_imp, ("WITHDRAWAL", "DEPOSIT")) == "WITHDRAWAL"
            abierto.importe = -valor if es_retiro else valor
            res["movimientos"].append(abierto)
            if saldo is not None:
                anadir_control(saldo)
            ultimo, abierto = abierto, None
        elif ilegible is not None and abierto is not None:
            # Hay importe pero el OCR lo ha leído mal: se deduce con el siguiente saldo.
            dudosos.append((len(res["movimientos"]), ilegible["text"],
                            columna(ilegible, ("WITHDRAWAL", "DEPOSIT"))))
            res["movimientos"].append(abierto)
            if saldo is not None:
                anadir_control(saldo)
            ultimo, abierto = abierto, None
        elif saldo is not None and abierto is not None:
            # Saldo en una línea cuyo movimiento no tiene importe: NO es el saldo del anterior.
            res["avisos"].append(f"Page {n}: transaction without amount: '{abierto.descripcion}' "
                                 f"(the line has balance {saldo} but no amount was found).")
            abierto = None
        elif saldo is not None and ultimo is not None:
            anadir_control(saldo)

    cerrar_pendiente()
    if abierto is not None:
        res["avisos"].append(f"Page {n}: transaction without amount: '{abierto.descripcion}'.")
    for i, palabra, _ in dudosos:  # importes ilegibles sin un saldo posterior para deducirlos
        res["avisos"].append(f"{res['movimientos'][i].donde}: cannot read the amount "
                             f"'{palabra}' (OCR) of '{res['movimientos'][i].descripcion}'.")
    return res


def _orden_fecha(fecha: str | None):
    try:
        return datetime.strptime(fecha or "", "%d/%m/%Y")
    except ValueError:
        return datetime.max


# -------------------------------------------------------------------------- principal

def leer(lineas: list[str], ruta_pdf=None) -> list[Extracto]:
    paginas = _paginas_desde_pdf(ruta_pdf) if ruta_pdf is not None else _paginas_desde_texto(lineas)

    # 1) Cada página -> extracto. Una página sin saldo inicial continúa la anterior de esa cuenta.
    extractos = []
    for n, pagina in enumerate(paginas, start=1):
        r = _leer_pagina(pagina, n)
        for nota in r["deducidos"]:
            print(f"    Check: {nota}")
        if r["cuenta"] is None and not r["movimientos"] and r["saldo_inicial"] is None:
            continue
        if r["cuenta"] is None and extractos:
            r["cuenta"] = extractos[-1]["cuenta"]
        previo = next((e for e in reversed(extractos) if e["cuenta"] == r["cuenta"]), None)
        if r["saldo_inicial"] is None and previo is not None:
            base = len(previo["movimientos"])
            previo["movimientos"] += r["movimientos"]
            previo["controles"] += [(base + i, s) for i, s in r["controles"]]
            previo["avisos"] += r["avisos"]
            continue
        r["pagina"] = n
        extractos.append(r)

    # 2) Comprobación de cada extracto: saldo inicial + movimientos = saldo de cada día
    for e in extractos:
        if e["saldo_inicial"] is None:
            e["avisos"].append(f"Page {e['pagina']}: cannot find the BALANCE BROUGHT FORWARD.")
            continue
        acumulado, hechos = e["saldo_inicial"], 0
        for hasta, saldo in e["controles"]:
            acumulado += sum((m.importe for m in e["movimientos"][hechos:hasta]), Decimal("0"))
            hechos = hasta
            if abs(acumulado - saldo) > TOLERANCIA:
                donde = e["movimientos"][hasta - 1].donde if hasta else f"Page {e['pagina']}"
                e["avisos"].append(f"{donde}: calculated balance ({acumulado}) does not match the "
                                   f"statement ({saldo}).")
                acumulado = saldo  # se continúa desde el saldo del banco para no arrastrar el error
        acumulado += sum((m.importe for m in e["movimientos"][hechos:]), Decimal("0"))
        e["saldo_final"] = acumulado

    # 3) Juntar por cuenta, en orden de fechas
    cuentas: dict[str, Extracto] = {}
    for e in sorted(extractos, key=lambda e: (_orden_fecha(e["fecha_inicial"]), e.get("pagina", 0))):
        clave = e["cuenta"] or "SIN_NUMERO"
        ext = cuentas.get(clave)
        if ext is None:
            ext = cuentas[clave] = Extracto(banco=NOMBRE, cuenta=clave)
            ext.divisa = e["divisa"]
            ext.saldo_inicial = e["saldo_inicial"]
            ext._ultimo_saldo = None
        elif (ext._ultimo_saldo is not None and e["saldo_inicial"] is not None
              and abs(ext._ultimo_saldo - e["saldo_inicial"]) > TOLERANCIA):
            print(f"    Warning, account {clave}: the statement starting {e['fecha_inicial']} does not "
                  f"continue the previous balance ({ext._ultimo_saldo} -> {e['saldo_inicial']}). "
                  f"Is a statement missing in between?")
        ext.movimientos += e["movimientos"]
        ext.avisos += e["avisos"]
        ext._ultimo_saldo = e.get("saldo_final")
        ext.saldo_final = e.get("saldo_final")
    # Los saldos ya se han comprobado aquí (por días); comun.comprobar solo revisará las fechas.
    for ext in cuentas.values():
        ext.saldo_inicial = ext.saldo_final = None
    return list(cuentas.values())
