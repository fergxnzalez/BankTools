"""Lista de bancos que el programa sabe leer.
Para añadir un banco nuevo: crear bancos/nombre.py y añadirlo aquí.
  - Bancos que mandan PDF: detectar(texto) y leer(lineas, ruta_pdf)
  - Bancos que mandan CSV: detectar_csv(cabecera) y leer_csv(filas)
Los lectores creados con Claude (carpeta custom_readers/) se cargan solos y van PRIMERO."""

from . import adcb, citi, citipb, citipb_summary, enbd, hsbc, hsbc_card, scb, scpb, wio

# PDF (los de Citi Private Bank antes que citi: todos dicen "CITI"; SC Private Bank antes que scb)
DE_SERIE = [adcb, enbd, scpb, scb, hsbc, hsbc_card, citipb, citipb_summary, citi]
# Lectores creados con Claude que ya tienen un lector de serie mejor: se dejan de usar
SUSTITUIDOS = {nombre for b in DE_SERIE for nombre in getattr(b, "SUSTITUYE", ())}
BANCOS: list = []
BANCOS_CSV = [wio]            # movimientos en CSV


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
    BANCOS[:] = personalizados + [b for b in DE_SERIE if b.NOMBRE not in corregidos]


recargar()
