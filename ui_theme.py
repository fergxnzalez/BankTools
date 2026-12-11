"""Light, modern look for BankTools (ttk 'clam' theme with custom colours and the system font).
Every style call is protected: if a Tk version does not support an option, it is skipped
instead of stopping the program."""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk

HERE = Path(__file__).resolve().parent
IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform.startswith("win")

C = {
    "bg": "#F4F6FB",          # window background
    "surface": "#FFFFFF",     # header, text boxes, entries
    "border": "#DDE3EE",
    "text": "#1F2A44",
    "muted": "#66728A",
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "primary_soft": "#E8F0FE",
    "tab": "#E9EDF5",
    "success": "#15803D",
}
UI_FAMILY = "Helvetica Neue" if IS_MAC else "Segoe UI" if IS_WIN else "DejaVu Sans"
MONO_FAMILY = "Menlo" if IS_MAC else "Consolas" if IS_WIN else "DejaVu Sans Mono"
BASE = 13 if IS_MAC else 10
FONTS = {
    "base": (UI_FAMILY, BASE),
    "bold": (UI_FAMILY, BASE, "bold"),
    "small": (UI_FAMILY, BASE - 1),
    "title": (UI_FAMILY, BASE + 7, "bold"),
    "app": (UI_FAMILY, BASE + 9, "bold"),
    "mono": (MONO_FAMILY, BASE - 1),
}


def _try(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except tk.TclError:
        return None


def apply(root: tk.Tk) -> None:
    root.configure(background=C["bg"])
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        f = _try(tkfont.nametofont, name)
        if f is not None:
            _try(f.configure, family=UI_FAMILY, size=BASE)
    s = ttk.Style(root)
    _try(s.theme_use, "clam")
    cfg = lambda style, **kw: _try(s.configure, style, **kw)  # noqa: E731
    mp = lambda style, **kw: _try(s.map, style, **kw)          # noqa: E731

    cfg(".", background=C["bg"], foreground=C["text"], font=FONTS["base"], bordercolor=C["border"],
        lightcolor=C["bg"], darkcolor=C["bg"], troughcolor=C["tab"], focuscolor=C["primary"],
        selectbackground=C["primary"], selectforeground="white", fieldbackground=C["surface"])
    cfg("TFrame", background=C["bg"])
    cfg("Header.TFrame", background=C["surface"])
    cfg("TLabel", background=C["bg"], foreground=C["text"])
    cfg("Header.TLabel", background=C["surface"], foreground=C["text"], font=FONTS["app"])
    cfg("HeaderSub.TLabel", background=C["surface"], foreground=C["muted"], font=FONTS["small"])
    cfg("Title.TLabel", font=FONTS["title"], foreground=C["text"])
    cfg("Muted.TLabel", foreground=C["muted"])
    cfg("Status.TLabel", foreground=C["muted"], font=FONTS["small"])

    cfg("TButton", background=C["surface"], foreground=C["text"], bordercolor=C["border"],
        lightcolor=C["surface"], darkcolor=C["surface"], padding=(14, 7), relief="flat")
    mp("TButton", background=[("disabled", C["bg"]), ("pressed", C["tab"]), ("active", C["primary_soft"])],
       foreground=[("disabled", "#A0A8B8")], bordercolor=[("active", C["primary"])])
    cfg("Accent.TButton", background=C["primary"], foreground="white", bordercolor=C["primary"],
        lightcolor=C["primary"], darkcolor=C["primary"], font=FONTS["bold"], padding=(18, 8))
    mp("Accent.TButton", background=[("disabled", "#9DB7F0"), ("pressed", C["primary_hover"]),
                                     ("active", C["primary_hover"])],
       foreground=[("disabled", "white")], bordercolor=[("active", C["primary_hover"])])

    cfg("TLabelframe", background=C["bg"], bordercolor=C["border"], lightcolor=C["bg"],
        darkcolor=C["bg"], relief="solid", borderwidth=1, padding=10)
    cfg("TLabelframe.Label", background=C["bg"], foreground=C["muted"], font=FONTS["bold"])
    cfg("TEntry", fieldbackground=C["surface"], bordercolor=C["border"], lightcolor=C["surface"],
        darkcolor=C["surface"], padding=6)
    mp("TEntry", bordercolor=[("focus", C["primary"])], lightcolor=[("focus", C["primary"])])
    cfg("TCombobox", fieldbackground=C["surface"], background=C["surface"], bordercolor=C["border"],
        lightcolor=C["surface"], darkcolor=C["surface"], arrowcolor=C["muted"], padding=5)
    mp("TCombobox", fieldbackground=[("readonly", C["surface"])], bordercolor=[("focus", C["primary"])])
    cfg("TCheckbutton", background=C["bg"], foreground=C["text"], indicatorcolor=C["surface"],
        indicatorbackground=C["surface"])
    mp("TCheckbutton", indicatorcolor=[("selected", C["primary"])], background=[("active", C["bg"])])
    cfg("TNotebook", background=C["bg"], bordercolor=C["border"], tabmargins=(12, 8, 12, 0))
    cfg("TNotebook.Tab", background=C["tab"], foreground=C["muted"], padding=(18, 9), bordercolor=C["border"],
        lightcolor=C["tab"], font=FONTS["bold"])
    mp("TNotebook.Tab", background=[("selected", C["bg"]), ("active", C["primary_soft"])],
       foreground=[("selected", C["primary"]), ("active", C["text"])],
       lightcolor=[("selected", C["bg"])])
    cfg("Horizontal.TProgressbar", background=C["primary"], troughcolor=C["tab"], bordercolor=C["tab"],
        lightcolor=C["primary"], darkcolor=C["primary"])
    cfg("Vertical.TScrollbar", background=C["tab"], troughcolor=C["bg"], bordercolor=C["bg"],
        arrowcolor=C["muted"], lightcolor=C["tab"], darkcolor=C["tab"])
    _try(root.option_add, "*TCombobox*Listbox.font", FONTS["base"])


def style_text(widget) -> None:
    """tk.Text / tk.Listbox are not ttk widgets: give them the same look."""
    _try(widget.configure, background=C["surface"], foreground=C["text"], relief="flat",
         highlightthickness=1, highlightbackground=C["border"], highlightcolor=C["primary"],
         selectbackground=C["primary"], selectforeground="white", borderwidth=0)
    if isinstance(widget, tk.Text):
        _try(widget.configure, font=FONTS["mono"], padx=10, pady=8, insertbackground=C["text"])
    else:
        _try(widget.configure, font=FONTS["base"], activestyle="none")


def header(root: tk.Tk, title: str, subtitle: str):
    """White bar with icon, app name and subtitle, at the top of the window."""
    bar = ttk.Frame(root, style="Header.TFrame", padding=(18, 12))
    icon = None
    png = HERE / "assets" / "icon_64.png"
    if png.exists():
        icon = _try(tk.PhotoImage, file=str(png))
        if icon is not None:
            small = _try(icon.subsample, 2) or icon
            label = ttk.Label(bar, image=small, style="Header.TLabel")
            label.image = small
            label.pack(side="left", padx=(0, 12))
    texts = ttk.Frame(bar, style="Header.TFrame")
    texts.pack(side="left")
    ttk.Label(texts, text=title, style="Header.TLabel").pack(anchor="w")
    ttk.Label(texts, text=subtitle, style="HeaderSub.TLabel").pack(anchor="w")
    line = tk.Frame(root, height=1, background=C["border"])
    return bar, line, icon


def set_window_icon(root: tk.Tk) -> None:
    """Window / Dock icon (on a Mac this also replaces the Python rocket in the Dock)."""
    png = HERE / "assets" / ("icon_1024.png" if IS_MAC else "icon_64.png")
    img = _try(tk.PhotoImage, file=str(png)) if png.exists() else None
    if img is not None:
        _try(root.iconphoto, True, img)
        root._icon_ref = img  # keep a reference (Tk forgets images without one)
    ico = HERE / "assets" / "icon.ico"
    if IS_WIN and ico.exists():
        _try(root.iconbitmap, default=str(ico))
