"""Left sidebar: app name and one entry per page (it replaces the row of tabs).
The pages are still a ttk.Notebook (with its tabs hidden), so notebook.select() keeps working
everywhere; the sidebar follows it and shows a red badge when a page title carries a number
(e.g. "Banks ⚠ 2" -> Banks  [2])."""
from __future__ import annotations

import re

from gui.common import *  # noqa: F401,F403

C, F = theme.C, theme.FONTS


class Sidebar(tk.Frame):
    def __init__(self, root, notebook, pages, version=""):
        """pages: [(page widget, icon name (assets/ui/nav_<name>.png), label)]."""
        super().__init__(root, background=C["side"], width=214)
        self.pack_propagate(False)
        self.notebook, self.items = notebook, []

        top = tk.Frame(self, background=C["side"])
        top.pack(fill="x", padx=18, pady=(22, 26))
        png = theme.HERE / "assets" / "icon_64.png"
        if png.exists():
            try:
                img = tk.PhotoImage(master=self, file=str(png)).subsample(2)
                logo = tk.Label(top, image=img, background=C["side"])
                logo.image = img
                logo.pack(side="left", padx=(0, 10))
            except tk.TclError:
                pass
        names = tk.Frame(top, background=C["side"])
        names.pack(side="left")
        tk.Label(names, text=APP_NAME, background=C["side"], foreground="white", font=F["app"]).pack(anchor="w")
        tk.Label(names, text="Statements & balances", background=C["side"], foreground=C["side_muted"],
                 font=F["small"]).pack(anchor="w")

        for page, icon, label in pages:
            self._item(page, icon, label)

        bottom = tk.Frame(self, background=C["side"])
        bottom.pack(side="bottom", fill="x", padx=20, pady=16)
        self.version = tk.Label(bottom, text=f"Version {version}" if version else "", background=C["side"],
                                foreground=C["side_muted"], font=F["small"], anchor="w")
        self.version.pack(fill="x")

        notebook.bind("<<NotebookTabChanged>>", lambda _e: self.sync(), add="+")
        self.after(200, self._poll)
        self.sync()

    def _item(self, page, icon, label):
        row = tk.Frame(self, background=C["side"], cursor="hand2")
        row.pack(fill="x", padx=10, pady=1)
        bar = tk.Frame(row, background=C["side"], width=3)
        bar.pack(side="left", fill="y")
        images = (theme.icon(f"nav_{icon}"), theme.icon(f"nav_{icon}_on"))
        if images[0] is not None and images[1] is not None:
            ic = tk.Label(row, image=images[0], background=C["side"])
        else:                                  # no images: a plain dot
            ic = tk.Label(row, text="\u2022", width=2, background=C["side"], foreground=C["side_text"],
                          font=F["icon"])
            images = None
        ic.pack(side="left", padx=(12, 10), pady=9)
        text = tk.Label(row, text=label, background=C["side"], foreground=C["side_text"], font=F["nav"],
                        anchor="w")
        text.pack(side="left", fill="x", expand=True)
        badge = tk.Label(row, text="", background=C["danger"], foreground="white", font=F["small_bold"], padx=6)
        item = {"page": page, "row": row, "bar": bar, "icon": ic, "text": text, "badge": badge, "label": label,
                "hover": False, "images": images}
        for w in (row, ic, text, badge):
            w.bind("<Button-1>", lambda _e, p=page: self.select(p))
            w.bind("<Enter>", lambda _e, it=item: self._hover(it, True))
            w.bind("<Leave>", lambda _e, it=item: self._hover(it, False))
        self.items.append(item)

    def select(self, page):
        self.notebook.select(page)
        self.sync()

    def _hover(self, item, on):
        item["hover"] = on
        self._paint(item)

    def _paint(self, item):
        selected = str(self.notebook.select()) == str(item["page"])
        bg = C["side_selected"] if selected else C["side_hover"] if item["hover"] else C["side"]
        fg = "white" if selected or item["hover"] else C["side_text"]
        for w in (item["row"], item["icon"], item["text"]):
            w.configure(background=bg)
        if item["images"]:
            item["icon"].configure(image=item["images"][1 if selected or item["hover"] else 0])
        else:
            item["icon"].configure(foreground=fg)
        item["text"].configure(foreground=fg, font=F["nav_bold"] if selected else F["nav"])
        item["bar"].configure(background=C["primary"] if selected else bg)

    def sync(self):
        for item in self.items:
            try:
                title = self.notebook.tab(item["page"], "text")
            except tk.TclError:
                continue
            count = re.search(r"(\d+)", title or "")
            if count and int(count.group(1)) > 0:
                item["badge"].configure(text=count.group(1))
                if not bool(item["badge"].winfo_manager()):
                    item["badge"].pack(side="right", padx=(0, 10))
            elif bool(item["badge"].winfo_manager()):
                item["badge"].pack_forget()
            self._paint(item)

    def _poll(self):
        """Page titles change elsewhere (e.g. the number of problems): follow them."""
        try:
            self.sync()
            self.after(800, self._poll)
        except tk.TclError:
            pass
