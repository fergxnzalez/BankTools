"""OCR of scanned pages with the text recognizer built into macOS (Apple Vision), 3.1.0.

100 % local: no model to download, no server, nothing leaves the Mac. It needs the small package
pyobjc-framework-Vision (requirements-extra.txt; installed once by itself if missing).
On Windows there is no OCR: scanned pages stay without text, as before.

Vision gives each piece of text with its box on the page. colocar() puts those pieces back on lines
and columns like pdfplumber's extract_text(layout=True), so the readers (and the anonymizer) work on
a scanned page exactly as on a normal PDF page.
"""

from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
INSTALL_MARKER = HERE / ".ocr_install_tried"
X_DENSITY = 7.25            # points per character, as pdfplumber's layout=True
PPP = 300                   # resolution of the page image (dots per inch)

_disponible: bool | None = None


def _importar():
    import Vision  # noqa: F401  (pyobjc-framework-Vision)
    import objc  # noqa: F401
    from Foundation import NSData  # noqa: F401


def disponible() -> bool:
    """True on a Mac with Apple Vision usable from Python. Installs pyobjc-framework-Vision once if missing."""
    global _disponible
    if _disponible is not None:
        return _disponible
    _disponible = False
    if sys.platform != "darwin":
        return False
    try:
        _importar()
        _disponible = True
    except Exception:
        if instalar():
            try:
                import importlib
                importlib.invalidate_caches()
                _importar()
                _disponible = True
            except Exception:
                pass
    return _disponible


def paquete() -> str:
    """pyobjc-framework-Vision with the version of the pyobjc-core already installed (pywebview uses it):
    a newer Vision would upgrade pyobjc-core under the other pyobjc packages of the window."""
    try:
        from importlib.metadata import version
        return f"pyobjc-framework-Vision=={version('pyobjc-core')}"
    except Exception:
        return "pyobjc-framework-Vision"


def instalar() -> bool:
    """Installs the macOS OCR (needs Internet). At most one try a day if it fails."""
    import time
    if sys.platform != "darwin":
        return False
    try:
        if INSTALL_MARKER.exists() and time.time() - INSTALL_MARKER.stat().st_mtime < 86400:
            return False
        INSTALL_MARKER.write_text("1")
        print("    Installing the macOS OCR (pyobjc-framework-Vision), only this once...")
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                            "--prefer-binary", "-q", paquete()], capture_output=True, timeout=600)
        return r.returncode == 0
    except Exception:
        return False


def preparar() -> None:
    """At start-up on a Mac (in the background): installs the OCR if it is missing, so the first
    scanned PDF does not have to wait for it."""
    if sys.platform != "darwin":
        return
    try:
        _importar()
    except Exception:
        instalar()


def parece_escaneada(page, parte: float = 0.3) -> bool:
    """The page has an image that covers more than `parte` of it (a scanned sheet / photo)."""
    area = float(page.width) * float(page.height) or 1.0
    for img in page.images:
        w = float(img["x1"]) - float(img["x0"])
        h = float(img["bottom"]) - float(img["top"])
        if w * h > parte * area:
            return True
    return False


def necesita(page, texto_pdf: str) -> bool:
    """Read this page with OCR? No text and a big image, or only a few words (a stamp, a page number
    added digitally) on top of an image of the whole sheet."""
    n = len("".join(texto_pdf.split()))
    return (n < 20 and parece_escaneada(page)) or (n < 200 and parece_escaneada(page, 0.8))


# --------------------------------------------------------------------------- layout (pure, testable)
def colocar(piezas, ancho_pt: float, x_density: float = X_DENSITY) -> str:
    """piezas: [(text, x0, top, x1, bottom)] in points (top from the top of the page).
    -> text with lines and columns (each piece starts at the column of its x0, like layout=True).
    Pieces whose vertical centres are close (less than half a line) go on the same line."""
    piezas = [p for p in piezas if str(p[0]).strip()]
    if not piezas:
        return ""
    alturas = sorted(p[4] - p[2] for p in piezas)
    linea = max(alturas[len(alturas) // 2], 1.0)          # typical text height
    filas: list[list] = []
    for p in sorted(piezas, key=lambda p: (p[2] + p[4]) / 2):
        centro = (p[2] + p[4]) / 2
        if filas and abs(centro - filas[-1][0]) <= 0.5 * linea:
            fila = filas[-1]
            fila[1].append(p)
            fila[0] = sum((q[2] + q[4]) / 2 for q in fila[1]) / len(fila[1])
        else:
            filas.append([centro, [p]])
    salida, previo = [], None
    for centro, grupo in filas:
        if previo is not None and centro - previo > 2.5 * linea:
            salida.append("")                              # a visible gap: one empty line, as layout does
        previo = centro
        texto = ""
        for t, x0, *_ in sorted(grupo, key=lambda p: p[1]):
            col = max(int(round(x0 / x_density)), 0)
            if texto:
                col = max(col, len(texto) + 1)
            texto = texto.ljust(col) + " ".join(str(t).split())
        salida.append(texto.rstrip())
    ancho = int(ancho_pt / x_density)
    return "\n".join(l.ljust(ancho) if len(l) < ancho else l for l in salida)


# --------------------------------------------------------------------------- Apple Vision
def _vision(png: bytes) -> list[tuple]:
    """[(text, x, y, w, h)] normalised 0-1, origin at the bottom-left (Vision's boxes)."""
    import objc
    import Vision
    from Foundation import NSData
    with objc.autorelease_pool():
        datos = NSData.dataWithBytes_length_(png, len(png))
        handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(datos, None)
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        req.setUsesLanguageCorrection_(False)        # amounts, codes and dates: no "corrections"
        try:
            req.setRecognitionLanguages_(["en-US"])
        except Exception:
            pass
        ok, error = handler.performRequests_error_([req], None)
        if not ok:
            raise RuntimeError(f"macOS OCR failed: {error}")
        salida = []
        for obs in req.results() or []:
            cands = obs.topCandidates_(1)
            if not cands:
                continue
            caja = obs.boundingBox()
            salida.append((str(cands[0].string()), caja.origin.x, caja.origin.y,
                           caja.size.width, caja.size.height))
        return salida


def texto(page) -> str:
    """Text of a scanned page read with Apple Vision ('' if there is no OCR or it fails)."""
    if not disponible():
        return ""
    try:
        img = page.to_image(resolution=PPP).original
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        cajas = _vision(buf.getvalue())
    except Exception as e:
        print(f"    OCR could not read a page: {type(e).__name__}: {e}")
        return ""
    W, H = float(page.width), float(page.height)
    piezas = [(t, x * W, (1 - y - h) * H, (x + w) * W, (1 - y) * H) for t, x, y, w, h in cajas]
    return colocar(piezas, W)
