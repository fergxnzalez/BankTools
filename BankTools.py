"""BankTools: bank statements -> CSV for the accounting program, archive (Library), viewer,
average balances report, and bank readers (with Claude, which only ever receives anonymized text).
Everything runs on this computer. Python 3.10+.

Since 3.0 the window is a local web page (gui_web/) shown with pywebview. If pywebview is not
installed or cannot open a window, the classic Tk window (gui/, one module per tab) opens instead;
'--tk' or the file interface_tk.txt always opens the classic one.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from gui.common import (APP_NAME, TkinterDnD, install_drag_and_drop, make_root, theme, threading,  # noqa: E402
                        tk, ttk)
from gui.balances_tab import BalancesTab  # noqa: E402
from gui.banks_tab import BanksTab  # noqa: E402
from gui.convert_tab import StatementsTab  # noqa: E402
from gui.library_tab import LibraryTab  # noqa: E402
from gui.menu import build_menu  # noqa: E402
from gui.problems_panel import ProblemsTab  # noqa: E402
from gui.settings_tab import SettingsTab  # noqa: E402
from gui.update_bar import UpdateBar  # noqa: E402
from gui.viewer_tab import ViewerTab  # noqa: E402


def build_window(root, background=True):
    """All the tabs. background=False: nothing runs in the background (self test)."""
    root.title(APP_NAME)
    width = min(1180, root.winfo_screenwidth() - 60)
    height = min(820, root.winfo_screenheight() - 120)    # never taller than the screen
    root.geometry(f"{width}x{height}+30+30")
    root.minsize(min(900, width), min(600, height))
    theme.apply(root)
    theme.set_window_icon(root)
    content = ttk.Frame(root)
    update_bar = UpdateBar(content, root, check=background)
    update_bar.pack(fill="x", side="bottom")
    notebook = ttk.Notebook(content, style="Hidden.TNotebook")
    notebook.pack(fill="both", expand=True, padx=14, pady=(14, 4))

    convert = StatementsTab(notebook)
    viewer = ViewerTab(notebook, convert._output_dir)
    library_tab = LibraryTab(notebook, notebook, viewer)
    balances = BalancesTab(notebook)

    # Banks: problems first (what needs attention), then the readers
    banks_page = ttk.Frame(notebook)
    inner = ttk.Notebook(banks_page)
    inner.pack(fill="both", expand=True, padx=14, pady=(14, 0))
    banks = BanksTab(inner, inner, viewer)
    banks.outer = (notebook, banks_page)

    def changed():
        library_tab.refresh()
        viewer.refresh()
        banks.refresh()
    problems = ProblemsTab(inner, inner, banks, convert._output_dir, changed)
    problems.outer = (notebook, banks_page)
    inner.add(problems, text="Problems")
    inner.add(banks, text="Readers")
    banks.problems_tab = convert.problems_tab = problems
    convert.claude_tab, convert.viewer, convert.notebook, convert.library_tab = banks, viewer, notebook, library_tab
    settings = SettingsTab(notebook, root, update_bar, library_tab)

    notebook.add(convert, text="Convert")
    notebook.add(library_tab, text="Library")
    notebook.add(viewer, text="Viewer")
    notebook.add(balances, text="Average balances")
    notebook.add(banks_page, text="Banks")
    notebook.add(settings, text="Settings")
    import updater
    from gui.sidebar import Sidebar
    sidebar = Sidebar(root, notebook, [(convert, "convert", "Convert"), (library_tab, "library", "Library"),
                                       (viewer, "viewer", "Viewer"), (balances, "balances", "Average balances"),
                                       (banks_page, "banks", "Banks"), (settings, "settings", "Settings")],
                      version=updater.current_version())
    sidebar.pack(side="left", fill="y")
    content.pack(side="left", fill="both", expand=True)
    problems.refresh()           # shows the number of problems in the tab titles
    build_menu(root, notebook, {"convert": convert, "library": library_tab, "viewer": viewer, "balances": balances,
                                "banks": banks_page, "settings": settings, "problems": problems}, update_bar)

    if background:
        if TkinterDnD is None:  # drag and drop not installed yet (e.g. after an update): try once, quietly
            threading.Thread(target=install_drag_and_drop, daemon=True).start()
        if sys.platform == "darwin":  # BankTools.app in Applications (created / updated in the background)
            import mac_app
            threading.Thread(target=mac_app.ensure, daemon=True).start()
    return notebook


CLASSIC_FILE = HERE / "interface_tk.txt"        # exists = always the classic (Tk) window
WEB_MARKER = HERE / ".web_install_tried"


def selftest_web() -> None:
    """The new window without showing it: its files and every list it asks Python for."""
    from gui_web.api import Api
    for name in ("index.html", "app.css", "app.js"):
        if not (HERE / "gui_web" / name).is_file():
            raise FileNotFoundError(f"gui_web/{name} is missing")
    api = Api()
    api.state()
    api.library()
    api.problems()
    api.readers()
    api.viewer_files()
    api.balances_info()
    try:
        import webview  # noqa: F401
        print("SELFTEST-WEB-OK")
    except Exception:
        print("SELFTEST-WEB-OK (pywebview not installed: the classic window is used)")


def selftest() -> int:
    """Opens every tab without showing the window (checks an installation)."""
    selftest_web()
    try:
        root = make_root()
    except tk.TclError as exc:          # no screen available
        print(f"SELFTEST-SKIPPED {exc}")
        return 0
    root.withdraw()
    build_window(root, background=False)
    root.update()
    root.destroy()
    print("SELFTEST-OK")
    return 0


def web_available() -> bool:
    try:
        import webview  # noqa: F401
        return True
    except Exception:
        return False


def install_web_window() -> None:
    """pywebview is not installed (e.g. after updating from 2.x without Internet): installs it once in
    the background. The new window is used from the next start; until then, the classic one."""
    import subprocess
    extra = HERE / "requirements-extra.txt"
    if WEB_MARKER.exists() or not extra.exists():
        return
    try:
        WEB_MARKER.write_text("1")
        subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--prefer-binary",
                        "-q", "-r", str(extra)], capture_output=True, timeout=600)
    except Exception:
        pass


def use_classic() -> bool:
    return "--tk" in sys.argv or CLASSIC_FILE.exists()


def run_classic():
    root = make_root()
    build_window(root)
    root.mainloop()


def main():
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if sys.platform == "darwin":        # OCR of scanned PDFs (3.1.0): installed in the background if missing
        from bancos import ocr
        threading.Thread(target=ocr.preparar, daemon=True).start()
    if not use_classic():
        if web_available():
            from gui_web import app
            if app.run(debug="--debug" in sys.argv):
                return
        else:       # not daemon: the installation finishes even if the window is closed meanwhile
            threading.Thread(target=install_web_window).start()
    run_classic()


if __name__ == "__main__":
    main()
