"""Conexión con el modelo local de LM Studio (Qwen3-VL) para leer páginas escaneadas.

Todo va a http://localhost:1234, es decir, al propio ordenador. Los proxies están desactivados
a propósito para que ninguna petición pueda salir a internet.

Requisito: LM Studio abierto, con el modelo Qwen3-VL cargado y el servidor encendido
(pestaña Developer > Status: Running).
"""

import base64
import io
import json
import re
import urllib.error
import urllib.request

URL = "http://localhost:1234/v1"

# Sin proxies: las peticiones solo pueden ir a este mismo ordenador
_abrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


class ErrorModelo(Exception):
    """El modelo no ha respondido bien (error de LM Studio, tiempo agotado, JSON roto...)."""


def _pedir(ruta: str, datos: dict | None = None, timeout: int = 600) -> dict:
    cuerpo = json.dumps(datos).encode("utf-8") if datos is not None else None
    req = urllib.request.Request(URL + ruta, data=cuerpo,
                                 headers={"Content-Type": "application/json"})
    with _abrir(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def modelo_disponible() -> str:
    """Devuelve el nombre del modelo de visión que hay en LM Studio."""
    try:
        datos = _pedir("/models", timeout=10)
    except Exception:
        raise RuntimeError(
            "Cannot connect to LM Studio. Open LM Studio, load the vision model "
            "and in the Developer tab set the server to 'Running'."
        )
    ids = [m["id"] for m in datos.get("data", [])]
    vision = [i for i in ids if "vl" in i.lower()]
    if not (vision or ids):
        raise RuntimeError("LM Studio has no model loaded.")
    return (vision or ids)[0]


def imagen_pagina(pagina, ppp: int) -> str:
    """Convierte una página del PDF (pdfplumber) en imagen PNG codificada en base64."""
    img = pagina.to_image(resolution=ppp).original
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def leer_tabla(modelo: str, imagen_b64: str, instrucciones: str, esquema: dict) -> dict:
    """Envía la imagen al modelo local y devuelve el JSON con la tabla."""
    datos = {
        "model": modelo,
        "temperature": 0,
        "max_tokens": 8192,
        "messages": [
            {"role": "system", "content": instrucciones},
            {"role": "user", "content": [
                {"type": "text", "text": "Extract the transactions table from this page."},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + imagen_b64}},
            ]},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "tabla", "strict": True, "schema": esquema},
        },
    }
    try:
        respuesta = _pedir("/chat/completions", datos)
        texto = respuesta["choices"][0]["message"]["content"].strip()
        texto = re.sub(r"^```(?:json)?\s*|\s*```$", "", texto)  # por si viene entre ```
        return json.loads(texto)
    except urllib.error.HTTPError as e:
        detalle = e.read().decode("utf-8", "replace")[:300]
        raise ErrorModelo(f"LM Studio returned error {e.code}: {detalle}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ErrorModelo(f"no response from LM Studio ({e})")
    except (ValueError, KeyError, IndexError) as e:
        raise ErrorModelo(f"invalid response from the model ({e})")
