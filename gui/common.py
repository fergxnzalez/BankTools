"""Shared pieces of the BankTools window: helpers, drag and drop, PDF passwords."""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import queue
import subprocess
import sys
import threading
import traceback
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent      # the BankTools folder
sys.path.insert(0, str(HERE))

import tkinter as tk  # noqa: E402
import ui_theme as theme  # noqa: E402
from bancos.comun import archivo_oculto  # noqa: E402,F401
from tkinter import filedialog, messagebox, simpledialog, ttk  # noqa: E402

APP_NAME = "BankTools"

# Drag and drop (optional library tkinterdnd2). Without it, every "Browse" button still works.
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except Exception:  # not installed / not loadable on this computer
    DND_FILES, TkinterDnD = None, None
DND_OK = False


def install_drag_and_drop():
    """Installs the optional drag-and-drop library in the background, once. Active from the next start."""
    marker = HERE / ".dnd_install_tried"
    extra = HERE / "requirements-extra.txt"
    if marker.exists() or not extra.exists():
        return
    try:
        marker.write_text("1")
        subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--prefer-binary",
                        "-q", "-r", str(extra)], capture_output=True, timeout=300)
    except Exception:
        pass


def make_root():
    """Main window with drag and drop if the library works on this computer."""
    global DND_OK
    if TkinterDnD is not None:
        try:
            root = TkinterDnD.Tk()
            DND_OK = True
            return root
        except Exception:
            DND_OK = False
    return tk.Tk()


def enable_drop(widget, callback, extensions=()) -> bool:
    """Lets the person drop files on 'widget'; callback(list of Path) gets those with the right
    extension. Returns False if drag and drop is not available."""
    if not DND_OK:
        return False
    def on_drop(event):
        paths = [Path(p) for p in widget.tk.splitlist(event.data)]
        files = []
        for p in paths:
            if p.is_dir():
                files += sorted(f for f in p.iterdir() if f.is_file())
            else:
                files.append(p)
        files = [f for f in files if not archivo_oculto(f)]       # "._x.pdf" (Mac metadata) etc.
        if extensions:
            files = [f for f in files if f.suffix.lower() in extensions]
        if files:
            widget.after(10, lambda: callback(files))
        else:
            messagebox.showinfo(APP_NAME, "Those files cannot be used here. Accepted: " + ", ".join(extensions))
        return getattr(event, "action", None)
    try:
        widget.drop_target_register(DND_FILES)
        widget.dnd_bind("<<Drop>>", on_drop)
        return True
    except Exception:
        return False


def drop_zone(parent, text, callback, extensions=(), height=2):
    """A light-blue 'drop files here' area (only if drag and drop works). Returns the widget or None."""
    if not DND_OK:
        return None
    zone = ttk.Frame(parent, style="Soft.TFrame", padding=(16, 12), cursor="hand2")
    label = ttk.Label(zone, text=f"\u2193  {text}", style="Soft.TLabel", font=theme.FONTS["bold"],
                      foreground=theme.C["primary"], anchor="center")
    label.pack(fill="x")
    if not enable_drop(zone, callback, extensions):
        zone.destroy()
        return None
    enable_drop(label, callback, extensions)
    return zone


DEFAULT_OUTPUT = HERE / "output"
MODE_FILE = HERE / "output_mode.txt"      # "account" (default) or "statement"


def per_account_mode() -> bool:
    try:
        return MODE_FILE.read_text(encoding="utf-8").strip() != "statement"
    except OSError:
        return True


def open_folder(path):
    path = str(path)
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as exc:
        messagebox.showerror("Cannot open folder", str(exc))


class QueueWriter:
    """Sends print() output from the bank readers to the log window."""

    def __init__(self, q):
        self.q, self.buffer = q, ""

    def write(self, text):
        self.buffer += text
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            self.q.put(("log", line))
        return len(text)

    def flush(self):
        if self.buffer:
            self.q.put(("log", self.buffer))
            self.buffer = ""


# PDF passwords typed in this session: kept in memory only, never saved or shown.
SESSION_PASSWORDS: list[str] = []


def unlock_pdfs(parent, paths):
    """Before processing: asks the password of every protected PDF (passwords already typed in
    this session are tried first). Returns (paths to process, names skipped)."""
    try:
        from bancos.comun import PasswordRequired, probar_contrasenas
    except ModuleNotFoundError:
        return list(paths), []
    ready, skipped = [], []
    for path in paths:
        if Path(path).suffix.lower() != ".pdf":
            ready.append(path)
            continue
        typed, wrong = None, False
        while True:
            try:
                probar_contrasenas(path, SESSION_PASSWORDS + ([typed] if typed else []))
                if typed and typed not in SESSION_PASSWORDS:
                    SESSION_PASSWORDS.append(typed)
                ready.append(path)
                break
            except PasswordRequired:
                name = Path(path).name
                prompt = (f"Wrong password for:\n{name}\n\nTry again, or press Cancel to skip this file."
                          if wrong else
                          f"This PDF is protected with a password:\n{name}\n\nType the password "
                          "(it is only kept while BankTools is open, never saved):")
                typed = simpledialog.askstring("PDF password", prompt, show="*", parent=parent)
                if typed is None:
                    skipped.append(name)
                    break
                wrong = True
            except Exception:
                ready.append(path)  # other problems (damaged file...) are reported when processing
                break
    return ready, skipped


def footer(tab):
    """Bar fixed at the bottom of a page for its main buttons: always visible, whatever the window size."""
    bar = ttk.Frame(tab)
    bar.pack(side="bottom", fill="x", pady=(12, 0))
    return bar


def scrollable(tab):
    """Scrollable area (mouse wheel / trackpad) for tabs with a lot of content. Returns the inner frame."""
    outer = ttk.Frame(tab)
    outer.pack(fill="both", expand=True)
    canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0, background=theme.C["bg"])
    bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
    inner = ttk.Frame(canvas)
    window = canvas.create_window((0, 0), window=inner, anchor="nw")
    canvas.configure(yscrollcommand=bar.set)
    canvas.pack(side="left", fill="both", expand=True)

    def resize(_event=None):
        canvas.configure(scrollregion=canvas.bbox("all"))
        canvas.itemconfigure(window, width=canvas.winfo_width())
        needs = inner.winfo_reqheight() > canvas.winfo_height()
        if needs and not bar.winfo_ismapped():
            bar.pack(side="right", fill="y")
        elif not needs and bar.winfo_ismapped():
            bar.pack_forget()
    inner.bind("<Configure>", resize)
    canvas.bind("<Configure>", resize)

    def wheel(event):
        if inner.winfo_reqheight() <= canvas.winfo_height():
            return
        if getattr(event, "num", None) in (4, 5):
            step = -1 if event.num == 4 else 1
        else:
            step = -1 * (event.delta // 120 if abs(event.delta) >= 120 else event.delta)
        canvas.yview_scroll(int(step), "units")
    canvas.bind("<Enter>", lambda _e: (canvas.bind_all("<MouseWheel>", wheel),
                                       canvas.bind_all("<Button-4>", wheel), canvas.bind_all("<Button-5>", wheel)))
    canvas.bind("<Leave>", lambda _e: (canvas.unbind_all("<MouseWheel>"), canvas.unbind_all("<Button-4>"),
                                       canvas.unbind_all("<Button-5>")))
    return inner


def heading(parent, title, subtitle="", help_text=""):
    """Page title, one short line under it and a "Help" link on the right with the details."""
    row = ttk.Frame(parent)
    row.pack(fill="x", pady=(0, 14))
    texts = ttk.Frame(row)
    texts.pack(side="left", fill="x", expand=True)
    ttk.Label(texts, text=title, style="Title.TLabel").pack(anchor="w")
    if subtitle:
        ttk.Label(texts, text=subtitle, style="Muted.TLabel").pack(anchor="w", pady=(2, 0))
    if help_text:
        ttk.Button(row, text="\u24D8  Help", style="Ghost.TButton",
                   command=lambda: messagebox.showinfo(title, help_text)).pack(side="right", anchor="n")
    return row


def card(parent, title="", subtitle="", padding=None, **pack):
    """White rounded panel. Returns the frame to put things in (widgets inside use the Card.* styles).
    'pack' options are used to place it (default: fill x)."""
    box = ttk.Frame(parent, style="Card.TFrame", padding=16 if padding is None else padding)
    box.pack(**(pack or {"fill": "x"}))
    if title:
        head = ttk.Frame(box, style="Plain.Card.TFrame")
        head.pack(fill="x", pady=(0, 10))
        ttk.Label(head, text=title, style="Card.Section.TLabel").pack(side="left")
        if subtitle:
            ttk.Label(head, text=subtitle, style="Card.Muted.TLabel").pack(side="left", padx=(10, 0))
        box.head = head
    return box


def row(parent, on_card=True, **pack):
    """Horizontal row inside a card (or on the page)."""
    frame = ttk.Frame(parent, style="Plain.Card.TFrame" if on_card else "TFrame")
    pack.setdefault("fill", "x")
    frame.pack(**pack)
    return frame


def empty_state(parent, icon, title, text="", buttons=(), style="Soft"):
    """Big friendly message where a list would be empty (instead of an empty white box).
    buttons: [(label, command, accent?)]. style: "Soft" (blue) or "Success" (green)."""
    box = ttk.Frame(parent, style=f"{style}.TFrame")
    inner = ttk.Frame(box, style=f"{style}Plain.TFrame", padding=0)
    inner.place(relx=0.5, rely=0.5, anchor="center")
    prefix = "Soft" if style == "Soft" else "SuccessBox"
    image = theme.icon(f"big_{icon}")
    if image is not None:
        ttk.Label(inner, image=image, style=f"{'Soft' if style == 'Soft' else 'SuccessBox'}Muted.TLabel").pack()
    ttk.Label(inner, text=title, style="SoftTitle.TLabel" if style == "Soft" else "SuccessBox.TLabel").pack(
        pady=(4, 2))
    if text:
        ttk.Label(inner, text=text, style=f"{prefix}Muted.TLabel" if style != "Soft" else "SoftMuted.TLabel",
                  justify="center", wraplength=460).pack()
    if buttons:
        line = ttk.Frame(inner, style=f"{style}Plain.TFrame", padding=0)
        line.pack(pady=(14, 0))
        for label, command, accent in buttons:
            ttk.Button(line, text=label, command=command,
                       **({"style": "Accent.TButton"} if accent else {})).pack(side="left", padx=4)
    box.configure(height=220)
    return box


def more_menu(parent, items, text="More  \u25BE"):
    """'More ▾' button with secondary actions: items = [(label, command)] (None = separator)."""
    button = ttk.Menubutton(parent, text=text, direction="below")
    menu = tk.Menu(button, tearoff=False)
    _fill_menu(menu, items)
    button["menu"] = menu
    return button


def _fill_menu(menu, items):
    for item in items:
        if item is None:
            menu.add_separator()
        else:
            menu.add_command(label=item[0], command=item[1])


def context_menu(widget, items, before=None):
    """Right-click menu (also Ctrl+click on a Mac). before(event): e.g. select the row under the mouse."""
    menu = tk.Menu(widget, tearoff=False)
    _fill_menu(menu, items)

    def popup(event):
        if before is not None:
            before(event)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
    for seq in ("<Button-3>", "<Button-2>" if sys.platform == "darwin" else None,
                "<Control-Button-1>" if sys.platform == "darwin" else None):
        if seq:
            widget.bind(seq, popup)
    return menu


def select_row_under_mouse(tree):
    """For context menus on a Treeview: the row under the mouse becomes the selection (if not already)."""
    def before(event):
        iid = tree.identify_row(event.y)
        if iid and iid not in tree.selection():
            tree.selection_set(iid)
    return before


def table(parent, columns=(), show="tree headings", height=10, **kw):
    """Treeview with a thin scrollbar, inside the given frame. Returns (tree, frame)."""
    frame = ttk.Frame(parent, style="Plain.Card.TFrame")
    tree = ttk.Treeview(frame, columns=columns, show=show, height=height, **kw)
    bar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=bar.set)
    tree.pack(side="left", fill="both", expand=True)
    bar.pack(side="left", fill="y")
    return tree, frame


def scrolled_text(parent, height):
    """Read-only text box (logs, details) on a white card."""
    box = ttk.Frame(parent, style="Card.TFrame", padding=10)
    text = tk.Text(box, height=height, wrap="word", state="disabled")
    theme.style_text(text)
    bar = ttk.Scrollbar(box, orient="vertical", command=text.yview)
    text.configure(yscrollcommand=bar.set)
    text.pack(side="left", fill="both", expand=True)
    bar.pack(side="right", fill="y")
    return box, text
