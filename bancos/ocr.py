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

OSASCRIPT = "/usr/bin/osascript"
ultimo_error = ""           # why the last page could not be read (shown in the log and the anonymized .txt)
_instalando = None          # background installation of pyobjc-framework-Vision (one per session)


def _importar():
    import Vision  # noqa: F401  (pyobjc-framework-Vision)
    import objc  # noqa: F401
    from Foundation import NSData  # noqa: F401


def _pyobjc() -> bool:
    """Apple Vision importable from Python right now (checked every time: an installation running in the
    background may finish while the app is open). If it is missing, starts that installation once."""
    global _instalando
    try:
        import importlib
        importlib.invalidate_caches()
        _importar()
        return True
    except Exception:
        if sys.platform == "darwin" and _instalando is None:
            import threading
            _instalando = threading.Thread(target=instalar, daemon=True)
            _instalando.start()
        return False


def disponible() -> bool:
    """True on a Mac. 3.1.1: Vision is used through pyobjc when it is installed, and otherwise through
    osascript (JavaScript for Automation), which comes with macOS: nothing to install or wait for."""
    return sys.platform == "darwin" and (_pyobjc() or Path(OSASCRIPT).exists())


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
                            "--prefer-binary", "-q", paquete()], capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            print(f"    The macOS OCR package could not be installed: {(r.stderr or '').strip()[-300:]}")
        return r.returncode == 0
    except Exception as e:
        print(f"    The macOS OCR package could not be installed: {type(e).__name__}: {e}")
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
    """The images of the page cover more than `parte` of it (a scanned sheet / photo). 3.1.1: the areas
    are added up, because many scanners save a page as several strips (no single big image)."""
    area = float(page.width) * float(page.height) or 1.0
    total = 0.0
    for img in page.images:
        w = max(min(float(img["x1"]), float(page.width)) - max(float(img["x0"]), 0.0), 0.0)
        h = max(min(float(img["bottom"]), float(page.height)) - max(float(img["top"]), 0.0), 0.0)
        total += w * h
    return total > parte * area


def necesita(page, texto_pdf: str) -> bool:
    """Read this page with OCR? Practically no text (3.1.1: always, whatever its images look like: an
    empty page just gives no text), or only a few words (a stamp, a page number added digitally) on top
    of an image of the whole sheet."""
    n = len("".join(texto_pdf.split()))
    return n < 20 or (n < 200 and parece_escaneada(page, 0.8))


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


JXA = r"""
ObjC.import('Foundation');
ObjC.import('Vision');
function run(argv) {
  const url = $.NSURL.fileURLWithPath(argv[0]);
  const handler = $.VNImageRequestHandler.alloc.initWithURLOptions(url, $.NSDictionary.dictionary);
  const req = $.VNRecognizeTextRequest.alloc.init;
  req.setRecognitionLevel(0);              // VNRequestTextRecognitionLevelAccurate
  req.setUsesLanguageCorrection(false);
  try { req.setRecognitionLanguages($(['en-US'])); } catch (e) {}
  const err = Ref();
  if (!handler.performRequestsError($([req]), err)) {
    let why = 'unknown error';
    try { why = ObjC.unwrap(err[0].localizedDescription); } catch (e) {}
    throw new Error('Vision failed: ' + why);
  }
  const out = [];
  const res = req.results;
  const n = res ? res.count : 0;
  for (let i = 0; i < n; i++) {
    const obs = res.objectAtIndex(i);
    const c = obs.topCandidates(1);
    if (!c || c.count === 0) continue;
    const b = obs.boundingBox;
    out.push([ObjC.unwrap(c.objectAtIndex(0).string), b.origin.x, b.origin.y, b.size.width, b.size.height]);
  }
  return JSON.stringify(out);
}
"""


def _vision_jxa(png: bytes) -> list[tuple]:
    """Same as _vision() but through osascript (JavaScript for Automation), which every Mac has:
    works even when pyobjc-framework-Vision is not installed."""
    import json
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        imagen, script = Path(d) / "page.png", Path(d) / "ocr.js"
        imagen.write_bytes(png)
        script.write_text(JXA, encoding="utf-8")
        r = subprocess.run([OSASCRIPT, "-l", "JavaScript", str(script), str(imagen)],
                           capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise RuntimeError(f"osascript: {(r.stderr or r.stdout or '').strip()[-300:]}")
    return [tuple(x) for x in json.loads((r.stdout or "").strip() or "[]")]


def _leer(png: bytes) -> list[tuple]:
    """Vision through pyobjc if it is installed, otherwise (or if it fails) through osascript."""
    errores = []
    if _pyobjc():
        try:
            return _vision(png)
        except Exception as e:
            errores.append(f"pyobjc: {type(e).__name__}: {e}")
    else:
        errores.append("pyobjc-framework-Vision not installed")
    try:
        return _vision_jxa(png)
    except Exception as e:
        errores.append(f"{type(e).__name__}: {e}")
    raise RuntimeError(" | ".join(errores))


def texto(page) -> str:
    """Text of a scanned page read with Apple Vision ('' if there is no OCR or it fails)."""
    global ultimo_error
    if not disponible():
        return ""
    try:
        img = page.to_image(resolution=PPP).original
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        cajas = _leer(buf.getvalue())
    except Exception as e:
        ultimo_error = " ".join(f"{type(e).__name__}: {e}".split())[:500]
        print(f"    OCR could not read a page: {ultimo_error}")
        return ""
    if not cajas:
        ultimo_error = "the OCR found no text on the page"
    W, H = float(page.width), float(page.height)
    piezas = [(t, x * W, (1 - y - h) * H, (x + w) * W, (1 - y) * H) for t, x, y, w, h in cajas]
    return colocar(piezas, W)
