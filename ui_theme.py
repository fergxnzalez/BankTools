"""Modern look for BankTools: ttk 'clam' theme + rounded images (assets/ui/*.png) for buttons, fields,
cards, checkboxes, radio buttons, tabs and scrollbars. Every style call is protected: if a Tk version
does not support something (or an image is missing), that part simply keeps the plain look."""
from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk

HERE = Path(__file__).resolve().parent
UI = HERE / "assets" / "ui"
IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform.startswith("win")

C = {
    "bg": "#F3F5F9",          # page background
    "surface": "#FFFFFF",     # cards, tables, fields
    "border": "#E3E8F0",
    "text": "#111827",
    "muted": "#6B7280",
    "faint": "#9CA3AF",
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "primary_soft": "#EEF4FF",
    "select": "#DCE7FD",
    "tab": "#E9EDF5",
    "success": "#15803D",
    "danger": "#DC2626",
    "warning": "#B45309",
    # sidebar
    "side": "#0F1B33",
    "side_hover": "#17264A",
    "side_selected": "#213563",
    "side_text": "#B9C4DD",
    "side_muted": "#7D8AA8",
}
UI_FAMILY = "Helvetica Neue" if IS_MAC else "Segoe UI" if IS_WIN else "DejaVu Sans"
MONO_FAMILY = "Menlo" if IS_MAC else "Consolas" if IS_WIN else "DejaVu Sans Mono"
BASE = 13 if IS_MAC else 10
FONTS = {
    "base": (UI_FAMILY, BASE),
    "bold": (UI_FAMILY, BASE, "bold"),
    "small": (UI_FAMILY, BASE - 1),
    "small_bold": (UI_FAMILY, BASE - 1, "bold"),
    "section": (UI_FAMILY, BASE + 1, "bold"),
    "title": (UI_FAMILY, BASE + 8, "bold"),
    "app": (UI_FAMILY, BASE + 4, "bold"),
    "nav": (UI_FAMILY, BASE + 1),
    "nav_bold": (UI_FAMILY, BASE + 1, "bold"),
    "icon": (UI_FAMILY, BASE + 3),
    "big_icon": (UI_FAMILY, BASE + 22),
    "mono": (MONO_FAMILY, BASE - 1),
}
IMAGES: dict[str, tk.PhotoImage] = {}     # kept alive here (Tk forgets images without a reference)
_ROOT = None


def _try(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except (tk.TclError, TypeError, ValueError):
        return None


def _img(name):
    if name not in IMAGES:
        path = UI / f"{name}.png"
        IMAGES[name] = (_try(tk.PhotoImage, master=_ROOT, file=str(path), name=f"bt_{name}")
                        if path.exists() else None)
    return IMAGES[name]


def icon(name):
    """One of the drawn icons of assets/ui (e.g. "nav_convert", "big_upload"), or None."""
    return _img(name)


def _row_height(root) -> int:
    """Table row height in pixels from the real font height (fonts grow with the Windows display
    scale, e.g. 150 %, pixels do not)."""
    try:
        return int(tkfont.Font(root=root, font=FONTS["base"]).metrics("linespace") * 1.9) + 4
    except Exception:
        return int(BASE * 2.6)


def _names(s) -> tuple:
    try:
        return tuple(s.element_names() or ())
    except Exception:
        return ()


def _element(s, name, base, states=(), **kw):
    """Image element with state images: states = [("active", "btn_x_hover"), ...]."""
    first = _img(base)
    imgs = [(st, _img(n)) for st, n in states]
    if first is None or any(i is None for _, i in imgs):
        return False
    if name in _names(s):
        return True
    _try(s.element_create, name, "image", first, *imgs, **kw)
    return name in _names(s)


def apply(root: tk.Tk) -> None:
    global _ROOT
    _ROOT = root
    IMAGES.clear()
    root.configure(background=C["bg"])
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        f = _try(tkfont.nametofont, name)
        if f is not None:
            _try(f.configure, family=UI_FAMILY, size=BASE)
    s = ttk.Style(root)
    _try(s.theme_use, "clam")
    cfg = lambda style, **kw: _try(s.configure, style, **kw)  # noqa: E731
    mp = lambda style, **kw: _try(s.map, style, **kw)          # noqa: E731
    lay = lambda style, spec: _try(s.layout, style, spec)      # noqa: E731

    cfg(".", background=C["bg"], foreground=C["text"], font=FONTS["base"], bordercolor=C["border"],
        lightcolor=C["bg"], darkcolor=C["bg"], troughcolor=C["bg"], focuscolor=C["primary"],
        selectbackground=C["primary"], selectforeground="white", fieldbackground=C["surface"])

    # ---------------------------------------------------------------- frames and labels
    cfg("TFrame", background=C["bg"])
    cfg("Card.TFrame", background=C["surface"])
    cfg("Header.TFrame", background=C["surface"])
    for prefix, bg in (("", C["bg"]), ("Card.", C["surface"])):
        cfg(f"{prefix}TLabel", background=bg, foreground=C["text"])
        cfg(f"{prefix}Muted.TLabel", background=bg, foreground=C["muted"])
        cfg(f"{prefix}Status.TLabel", background=bg, foreground=C["muted"], font=FONTS["small"])
        cfg(f"{prefix}Section.TLabel", background=bg, foreground=C["text"], font=FONTS["section"])
        cfg(f"{prefix}Bold.TLabel", background=bg, foreground=C["text"], font=FONTS["bold"])
        cfg(f"{prefix}Link.TLabel", background=bg, foreground=C["primary"], font=FONTS["bold"])
        cfg(f"{prefix}Success.TLabel", background=bg, foreground=C["success"], font=FONTS["bold"])
        cfg(f"{prefix}Danger.TLabel", background=bg, foreground=C["danger"], font=FONTS["bold"])
    cfg("Title.TLabel", font=FONTS["title"], foreground=C["text"], background=C["bg"])
    cfg("Header.TLabel", background=C["surface"], foreground=C["text"], font=FONTS["app"])
    cfg("HeaderSub.TLabel", background=C["surface"], foreground=C["muted"], font=FONTS["small"])
    cfg("BigIcon.TLabel", background=C["surface"], foreground=C["primary"], font=FONTS["big_icon"])
    cfg("Soft.TFrame", background="#F5F8FF")
    cfg("Soft.TLabel", background="#F5F8FF", foreground=C["text"])
    cfg("SoftMuted.TLabel", background="#F5F8FF", foreground=C["muted"])
    cfg("SoftIcon.TLabel", background="#F5F8FF", foreground=C["primary"], font=FONTS["big_icon"])
    cfg("SoftTitle.TLabel", background="#F5F8FF", foreground=C["text"], font=FONTS["section"])
    cfg("Success.TFrame", background="#F0FAF4")
    cfg("SoftPlain.TFrame", background="#F5F8FF")
    cfg("SuccessPlain.TFrame", background="#F0FAF4")
    cfg("SuccessBox.TLabel", background="#F0FAF4", foreground=C["success"], font=FONTS["section"])
    cfg("SuccessBoxMuted.TLabel", background="#F0FAF4", foreground=C["muted"])
    cfg("SuccessIcon.TLabel", background="#F0FAF4", foreground=C["success"], font=FONTS["big_icon"])

    # rounded panels: Card (white), Soft (light blue: drop zones, empty states), Success (green)
    for style, image in (("Card.TFrame", "card"), ("Soft.TFrame", "soft"), ("Success.TFrame", "success")):
        if _element(s, f"BT.{image}", image, border=12, sticky="nsew"):
            lay(style, [(f"BT.{image}", {"sticky": "nsew", "children": [("Frame.padding", {"sticky": "nsew"})]})])
    cfg("Card.TFrame", padding=16)
    cfg("Soft.TFrame", padding=24)
    cfg("Success.TFrame", padding=24)
    cfg("Plain.Card.TFrame", background=C["surface"], padding=0)   # white area inside a card
    lay("Plain.Card.TFrame", [("Frame.border", {"sticky": "nsew"})])
    cfg("Plain.Card.TFrame", borderwidth=0, relief="flat")

    # ---------------------------------------------------------------- buttons
    cfg("TButton", background=C["bg"], foreground=C["text"], bordercolor=C["border"], lightcolor=C["surface"],
        darkcolor=C["surface"], padding=(14, 6), relief="flat", anchor="center", width=-6)
    mp("TButton", foreground=[("disabled", C["faint"])])
    cfg("Accent.TButton", foreground="white", font=FONTS["bold"], padding=(18, 7))
    mp("Accent.TButton", foreground=[("disabled", "white")])
    cfg("Ghost.TButton", foreground=C["primary"], font=FONTS["bold"], padding=(10, 5))
    cfg("Small.TButton", padding=(10, 4), font=FONTS["small"])
    cfg("Icon.TButton", padding=(8, 4), width=-2)
    for style, base in (("TButton", "btn_secondary"), ("Accent.TButton", "btn_primary"),
                        ("Ghost.TButton", "btn_ghost"), ("Small.TButton", "btn_secondary"),
                        ("Icon.TButton", "btn_secondary")):
        el = f"BT.{base}"
        if el in _names(s) or _element(
                s, el, base, [("disabled", f"{base}_disabled" if base != "btn_ghost" else base),
                              ("pressed", f"{base}_pressed"), ("active", f"{base}_hover")],
                border=8, sticky="nsew"):
            lay(style, [(el, {"sticky": "nsew", "children": [("Button.padding", {"sticky": "nsew", "children": [
                ("Button.label", {"sticky": "nsew"})]})]})])
    # menu button ("More ▾")
    cfg("TMenubutton", background=C["bg"], foreground=C["text"], padding=(14, 6), relief="flat",
        arrowcolor=C["muted"])
    if "BT.btn_secondary" in _names(s):
        lay("TMenubutton", [("BT.btn_secondary", {"sticky": "nsew", "children": [
            ("Menubutton.padding", {"sticky": "nsew", "children": [("Menubutton.label", {"sticky": ""})]})]})])

    # ---------------------------------------------------------------- fields
    if _element(s, "BT.field", "field", [("disabled", "field_disabled"), ("focus", "field_focus")],
                border=8, sticky="nsew", padding=(10, 6)):
        lay("TEntry", [("BT.field", {"sticky": "nsew", "children": [
            ("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]})]})])
        _element(s, "BT.chevron", "chevron", sticky="", padding=(0, 0, 4, 0))
        lay("TCombobox", [("BT.field", {"sticky": "nsew", "children": [
            ("BT.chevron", {"side": "right", "sticky": "ns"}),
            ("Combobox.padding", {"sticky": "nsew", "children": [("Combobox.textarea", {"sticky": "nsew"})]})]})])
    cfg("TEntry", fieldbackground=C["surface"], background=C["bg"], padding=(2, 3), foreground=C["text"],
        insertcolor=C["text"])
    mp("TEntry", fieldbackground=[("readonly", C["surface"])], foreground=[("disabled", C["muted"])])
    cfg("TCombobox", fieldbackground=C["surface"], background=C["bg"], padding=(2, 3),
        foreground=C["text"], arrowsize=14)
    mp("TCombobox", fieldbackground=[("readonly", C["surface"])], selectbackground=[("readonly", C["surface"])],
       selectforeground=[("readonly", C["text"])])
    _try(root.option_add, "*TCombobox*Listbox.font", FONTS["base"])
    _try(root.option_add, "*TCombobox*Listbox.selectBackground", C["select"])
    _try(root.option_add, "*TCombobox*Listbox.selectForeground", C["text"])

    # ---------------------------------------------------------------- checkboxes and radio buttons
    ok_check = _element(s, "BT.check", "check_off", [("disabled selected", "check_on_disabled"),
                                                     ("disabled", "check_off_disabled"),
                                                     ("selected", "check_on")], sticky="", padding=(0, 0, 8, 0))
    ok_radio = _element(s, "BT.radio", "radio_off", [("disabled selected", "radio_on_disabled"),
                                                     ("disabled", "radio_off_disabled"),
                                                     ("selected", "radio_on")], sticky="", padding=(0, 0, 8, 0))
    for prefix, bg in (("", C["bg"]), ("Card.", C["surface"])):
        for kind, ok, el in (("TCheckbutton", ok_check, "BT.check"), ("TRadiobutton", ok_radio, "BT.radio")):
            style = f"{prefix}{kind}"
            cfg(style, background=bg, foreground=C["text"], padding=(0, 3), indicatorcolor=C["surface"])
            mp(style, background=[("active", bg)], indicatorcolor=[("selected", C["primary"])],
               foreground=[("disabled", C["faint"])])
            name = kind[1:]
            if ok:
                lay(style, [(f"{name}.padding", {"sticky": "nsew", "children": [
                    (el, {"side": "left", "sticky": ""}),
                    (f"{name}.label", {"side": "left", "sticky": "nsew"})]})])

    # ---------------------------------------------------------------- tabs
    # Main tabs are hidden (the sidebar replaces them); inner tabs are rounded "pills"
    cfg("Hidden.TNotebook", background=C["bg"], borderwidth=0, tabmargins=0, padding=0, bordercolor=C["bg"],
        lightcolor=C["bg"], darkcolor=C["bg"])
    lay("Hidden.TNotebook", [("Notebook.client", {"sticky": "nsew"})])
    lay("Hidden.TNotebook.Tab", [])
    cfg("TNotebook", background=C["bg"], borderwidth=0, tabmargins=(0, 0, 0, 10), padding=0,
        bordercolor=C["bg"], lightcolor=C["bg"], darkcolor=C["bg"])
    lay("TNotebook", [("Notebook.client", {"sticky": "nsew"})])
    cfg("TNotebook.Tab", background=C["bg"], foreground=C["muted"], padding=(16, 7), font=FONTS["bold"],
        borderwidth=0)
    mp("TNotebook.Tab", foreground=[("selected", C["text"]), ("active", C["text"])],
       background=[("selected", C["bg"]), ("active", C["bg"])])
    if _element(s, "BT.tab", "tab", [("selected", "tab_selected"), ("active", "tab_hover")], border=8,
                sticky="nsew"):
        lay("TNotebook.Tab", [("BT.tab", {"sticky": "nsew", "children": [
            ("Notebook.padding", {"side": "top", "sticky": "nsew", "children": [
                ("Notebook.label", {"side": "top", "sticky": ""})]})]})])

    # ---------------------------------------------------------------- tables
    cfg("Treeview", background=C["surface"], fieldbackground=C["surface"], foreground=C["text"],
        bordercolor=C["surface"], lightcolor=C["surface"], darkcolor=C["surface"], borderwidth=0,
        rowheight=_row_height(root), font=FONTS["base"], indent=18)
    mp("Treeview", background=[("selected", C["select"])], foreground=[("selected", C["text"])])
    lay("Treeview", [("Treeview.treearea", {"sticky": "nsew"})])
    cfg("Treeview.Heading", background=C["surface"], foreground=C["muted"], font=FONTS["small_bold"],
        relief="flat", borderwidth=0, padding=(8, 8), lightcolor=C["surface"], darkcolor=C["surface"],
        bordercolor=C["border"])
    mp("Treeview.Heading", background=[("active", C["primary_soft"])], foreground=[("active", C["primary"])])

    # ---------------------------------------------------------------- scrollbars (thin, no arrows)
    for orient, base in (("Vertical", "thumb_v"), ("Horizontal", "thumb_h")):
        style = f"{orient}.TScrollbar"
        cfg(style, troughcolor=C["surface"], background="#CBD3DF", bordercolor=C["surface"],
            lightcolor=C["surface"], darkcolor=C["surface"], arrowsize=10, width=10, relief="flat")
        el = f"BT.{base}"
        thumb = el if _element(s, el, base, [("pressed", f"{base}_hover"), ("active", f"{base}_hover")],
                               border=5, sticky="nsew") else f"{orient}.Scrollbar.thumb"
        lay(style, [(f"{orient}.Scrollbar.trough", {"sticky": "ns" if orient == "Vertical" else "ew", "children": [
            (thumb, {"expand": "1", "sticky": "nsew"})]})])

    # ---------------------------------------------------------------- others
    cfg("Horizontal.TProgressbar", background=C["primary"], troughcolor="#E3E8F0", bordercolor="#E3E8F0",
        lightcolor=C["primary"], darkcolor=C["primary"], thickness=6)
    cfg("TPanedwindow", background=C["bg"])
    cfg("Sash", sashthickness=8, gripcount=0, background=C["bg"], lightcolor=C["bg"], bordercolor=C["bg"])
    cfg("TLabelframe", background=C["bg"], bordercolor=C["border"], relief="solid", borderwidth=1, padding=10)
    cfg("TLabelframe.Label", background=C["bg"], foreground=C["muted"], font=FONTS["bold"])
    cfg("TSeparator", background=C["border"])


def style_text(widget, on_card=True) -> None:
    """tk.Text / tk.Listbox are not ttk widgets: give them the same look (flat, no border inside cards)."""
    _try(widget.configure, background=C["surface"], foreground=C["text"], relief="flat",
         highlightthickness=0 if on_card else 1, highlightbackground=C["border"], highlightcolor=C["primary"],
         selectbackground=C["select"], selectforeground=C["text"], borderwidth=0)
    if isinstance(widget, tk.Text):
        _try(widget.configure, font=FONTS["mono"], padx=4, pady=4, insertbackground=C["text"])
    else:
        _try(widget.configure, font=FONTS["base"], activestyle="none")


def header(root: tk.Tk, title: str, subtitle: str):
    """Kept for small windows: white bar with icon, name and subtitle."""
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
