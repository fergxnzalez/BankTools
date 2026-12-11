"""The new BankTools window (3.0): the page in gui_web/ (HTML, CSS, JS, no Internet needed) shown by
pywebview, with Api as its bridge to Python.

run() returns False when the window cannot be opened (pywebview not installed, no WebView2 /
WebKit...): BankTools.py then opens the classic Tk window instead.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parent
HERE = WEB.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from gui_web.api import APP_NAME, Api, Dialogs  # noqa: E402


class WebviewDialogs(Dialogs):
    """Native file dialogs of pywebview."""

    def __init__(self, webview, get_window):
        self.webview, self.get_window = webview, get_window

    def _kind(self, name):
        dialog = getattr(self.webview, "FileDialog", None)
        if dialog is not None:
            return getattr(dialog, name)
        return getattr(self.webview, f"{name}_DIALOG")

    def open_files(self, title="", types=(), multiple=True):
        result = self.get_window().create_file_dialog(self._kind("OPEN"), allow_multiple=multiple,
                                                      file_types=tuple(types) + ("All files (*.*)",))
        return [str(p) for p in (result or [])]

    def folder(self, title=""):
        result = self.get_window().create_file_dialog(self._kind("FOLDER"))
        if isinstance(result, (list, tuple)):
            result = result[0] if result else ""
        return str(result or "")

    def save(self, title="", name="", types=()):
        result = self.get_window().create_file_dialog(self._kind("SAVE"), save_filename=name,
                                                      file_types=tuple(types))
        if isinstance(result, (list, tuple)):
            result = result[0] if result else ""
        return str(result or "")


def _drag_and_drop(window, api):
    """Files dropped on the window -> app.js (BT.dropped). Without it, the buttons still work."""
    try:
        from webview.dom import DOMEventHandler
    except Exception:
        return

    def on_drop(event):
        files = (event.get("dataTransfer") or {}).get("files") or []
        paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
        if paths:
            window.evaluate_js(f"window.BT && BT.dropped({json.dumps(paths)})")

    def on_loaded():
        try:
            window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True, stop_propagation=True)
        except Exception:
            pass
    window.events.loaded += on_loaded


def size(screen=None) -> tuple[int, int]:
    width, height = 1240, 840
    if screen is not None:
        try:
            width = min(width, screen.width - 60)
            height = min(height, screen.height - 120)       # never taller than the screen
        except Exception:
            pass
    return width, height


def run(debug: bool = False) -> bool:
    """Opens the window and returns True when it is closed; False if it cannot be opened."""
    try:
        import webview
    except Exception:
        return False
    holder: dict = {}
    api = Api(WebviewDialogs(webview, lambda: holder["window"]))
    try:
        screens = getattr(webview, "screens", None) or []
        width, height = size(screens[0] if screens else None)
        window = webview.create_window(APP_NAME, url=str(WEB / "index.html"), js_api=api, width=width, height=height,
                                       min_size=(960, 620), background_color="#F3F5F9", text_select=True)
        holder["window"] = api._window = window
        window.events.shown += lambda: holder.__setitem__("shown", True)
        _drag_and_drop(window, api)
        _background_tasks()
        webview.start(debug=debug, private_mode=False, storage_path=str(HERE / "cache" / "webview"))
    except Exception as exc:
        _log_error(exc)
        return bool(holder.get("shown"))
    return True


def _background_tasks():
    import threading
    if sys.platform == "darwin":  # BankTools.app in Applications (created / updated in the background)
        try:
            import mac_app
            threading.Thread(target=mac_app.ensure, daemon=True).start()
        except Exception:
            pass


def _log_error(exc) -> None:
    import datetime as dt
    import traceback
    try:
        with open(HERE / "banktools_error.log", "a", encoding="utf-8") as f:
            f.write(f"\n[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] New window could not open, classic window used:\n")
            f.write("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
    except OSError:
        pass
