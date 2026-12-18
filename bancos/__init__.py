"""Lista de bancos que el programa sabe leer.
Para añadir un banco nuevo: crear bancos/nombre.py y añadirlo aquí.
  - Bancos que mandan PDF: detectar(texto) y leer(lineas, ruta_pdf)
  - Bancos que mandan CSV: detectar_csv(cabecera) y leer_csv(filas)
  - Excel (.xls / .xlsx): detectar_excel(hojas, ruta) y leer_excel(hojas, ruta); hojas = {nombre: filas}
Los lectores creados con Claude (carpeta custom_readers/) se cargan solos y van PRIMERO."""

import re

from . import (adcb, citi, citipb, citipb_summary, enbd, hsbc, hsbc_card, hsbc_excel, hsbc_uae, hsbc_uae_card,
               scb, scpb, wio)

# PDF (los de Citi Private Bank antes que citi: todos dicen "CITI"; SC Private Bank antes que scb)
DE_SERIE = [adcb, enbd, scpb, scb, hsbc_uae, hsbc, hsbc_card, hsbc_uae_card, citipb, citipb_summary, citi, wio]
# Lectores creados con Claude que ya tienen un lector de serie mejor: se dejan de usar
SUSTITUIDOS = {nombre for b in DE_SERIE for nombre in getattr(b, "SUSTITUYE", ())}
BANCOS: list = []
BANCOS_CSV = [wio]            # movimientos en CSV
BANCOS_EXCEL = [hsbc_excel]   # movimientos en Excel


def recargar() -> None:
    """Vuelve a cargar los lectores de custom_readers/ (se modifica la MISMA lista)."""
    try:
        from claude_reader import load_custom_readers
        personalizados = load_custom_readers()
    except ImportError:
        personalizados = []
    personalizados = [b for b in personalizados
                      if getattr(b, "NOMBRE", "").removesuffix(" (custom)") not in SUSTITUIDOS]
    # Un lector de serie corregido con Claude (mismo NOMBRE) sustituye al de serie
    corregidos = {getattr(b, "NOMBRE", "").removesuffix(" (custom)") for b in personalizados}
    # Cuentas HSBC Premier / Advance (3.0.2): el lector de serie va ANTES que los creados con Claude
    # ("HSBC Premier", "HSBC Premier Account"...), que se saltaban filas sin saldo (430 / -430 el mismo
    # día: el saldo cuadra igual) o metían la tabla de Time Deposits. Si el de serie no cuadra con un
    # PDF, se sigue usando el creado con Claude (statements.convert_file prueba todos en orden).
    # 3.0.3: cualquier lector HSBC creado con Claude que no sea de tarjetas ("HSBC Custom"...)
    def _hsbc_cuentas(nombre: str) -> bool:
        n = " ".join(nombre.upper().split())
        return n.startswith("HSBC") and not re.search(r"CARD|VISA|MASTER|CREDIT", n)
    detras = [b for b in personalizados if _hsbc_cuentas(getattr(b, "NOMBRE", "").removesuffix(" (custom)"))
              and hsbc.NOMBRE not in corregidos]
    # 3.1.4: lo mismo con las tarjetas HSBC creadas con Claude ("HSBC Credit Card"...): van detrás de los
    # lectores de tarjetas de serie (HSBC HK y HSBC Emiratos), y se usan si el de serie no cuadra.
    def _hsbc_tarjetas(nombre: str) -> bool:
        n = " ".join(nombre.upper().split())
        return n.startswith("HSBC") and re.search(r"CARD|VISA|MASTER|CREDIT", n) is not None
    tarjetas = [b for b in personalizados if _hsbc_tarjetas(getattr(b, "NOMBRE", "").removesuffix(" (custom)"))
                and not {hsbc_card.NOMBRE, hsbc_uae_card.NOMBRE} & corregidos]
    delante = [b for b in personalizados if b not in detras and b not in tarjetas]
    serie = [b for b in DE_SERIE if b.NOMBRE not in corregidos]
    i = serie.index(hsbc) + 1 if hsbc in serie else len(serie)
    serie = serie[:i] + detras + serie[i:]
    ultimas = [serie.index(b) for b in (hsbc_card, hsbc_uae_card) if b in serie]
    j = max(ultimas) + 1 if ultimas else len(serie)
    BANCOS[:] = delante + serie[:j] + tarjetas + serie[j:]


recargar()
