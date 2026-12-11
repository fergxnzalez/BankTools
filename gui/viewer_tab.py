"""Viewer tab: a CSV next to its PDF."""
from __future__ import annotations

from gui.common import *  # noqa: F401,F403


class ViewerTab(ttk.Frame):
    """CSV created by BankTools next to its PDF, to check the result without leaving the app."""

    def __init__(self, parent, output_dir=lambda: DEFAULT_OUTPUT):
        super().__init__(parent, padding=14)
        self.output_dir = output_dir
        self.csv_files: list[Path] = []
        self.pdf: Path | None = None
        self.pages: list = []          # PDF page of each CSV row (when BankTools made the CSV)
        self.page = 1
        self.page_count = 0
        self.zoom = 100
        self.image = None
        self.info = tk.StringVar(value="")
        self.page_text = tk.StringVar(value="")
        heading(self, "Viewer", "Check a CSV next to its PDF.",
                "Pick a CSV from the output folder (or any other). If BankTools created it, its PDF opens "
                "next to it, and clicking a row shows the page where that transaction is.")

        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True)

        left = ttk.Frame(panes, padding=(0, 0, 4, 0))
        files = card(left, "CSV files", padding=(12, 12, 8, 8), fill="both", expand=True)
        self.list = tk.Listbox(files, width=24, exportselection=False)
        theme.style_text(self.list)
        ttk.Button(files, text="Open CSV...", command=self.open_csv, style="Small.TButton").pack(
            side="bottom", fill="x", pady=(8, 0))
        self.list.pack(fill="both", expand=True)
        self.list.bind("<<ListboxSelect>>", lambda _e: self._pick())
        context_menu(self.list, [("Refresh", self.refresh), ("Open CSV...", self.open_csv),
                                 ("Open PDF...", self.open_pdf)])
        panes.add(left, weight=1)

        middle = ttk.Frame(panes, padding=(4, 0, 4, 0))
        rows = card(middle, padding=(8, 4, 4, 8), fill="both", expand=True)
        self.table, frame = table(rows, ("n", "date", "amount", "desc"), show="headings")
        for col, title, width, anchor in (("n", "#", 40, "e"), ("date", "Date", 90, "w"),
                                          ("amount", "Amount", 105, "e"), ("desc", "Description", 260, "w")):
            self.table.heading(col, text=title, anchor=anchor)
            self.table.column(col, width=width, anchor=anchor, stretch=(col == "desc"))
        self.table.tag_configure("neg", foreground="#B42318")
        ttk.Label(rows, textvariable=self.info, style="Card.Status.TLabel").pack(side="bottom", anchor="w",
                                                                                 pady=(6, 0), padx=4)
        frame.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", lambda _e: self._row_selected())
        panes.add(middle, weight=3)

        right = ttk.Frame(panes, padding=(4, 0, 0, 0))
        pdf_card = card(right, padding=(10, 10, 6, 6), fill="both", expand=True)
        nav = row(pdf_card, pady=(0, 8))
        for label, command in (("\u2039", lambda: self.go(-1)), ("\u203A", lambda: self.go(1)),
                               ("\u2212", lambda: self.zoom_by(-20)), ("+", lambda: self.zoom_by(20))):
            ttk.Button(nav, text=label, command=command, style="Icon.TButton").pack(side="left", padx=(0, 4))
        ttk.Label(nav, textvariable=self.page_text, style="Card.Status.TLabel").pack(side="left", padx=6)
        holder = row(pdf_card, fill="both", expand=True)
        self.canvas = tk.Canvas(holder, background="#F7F8FA", highlightthickness=0)
        ys = ttk.Scrollbar(holder, orient="vertical", command=self.canvas.yview)
        xs = ttk.Scrollbar(holder, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        xs.pack(side="bottom", fill="x")
        self.canvas.pack(side="left", fill="both", expand=True)
        ys.pack(side="left", fill="y")
        self.canvas.bind("<Configure>", lambda _e: self._placeholder())
        panes.add(right, weight=2)
        self.bind("<Map>", lambda _e: self._first_view())
        self.refresh()

    # ------------------------------------------------------------ lists
    def _first_view(self):
        """When the Viewer is opened and nothing is shown yet: the most recent CSV (no empty table)."""
        if self.csv_files and not self.table.get_children() and not self.list.curselection():
            self.show(self.csv_files[0])

    def refresh(self):
        folder = Path(self.output_dir())
        files = sorted(folder.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True) if folder.exists() else []
        extra = [p for p in self.csv_files if p.parent != folder and p.exists()]
        self.csv_files = extra + files
        self.list.delete(0, "end")
        for p in self.csv_files:
            self.list.insert("end", p.name)

    def open_csv(self):
        path = filedialog.askopenfilename(title="Open CSV", filetypes=[("CSV", "*.csv")],
                                          initialdir=str(self.output_dir()))
        if path:
            self.show(Path(path))

    def open_pdf(self):
        path = filedialog.askopenfilename(title="Open PDF", filetypes=[("PDF", "*.pdf")])
        if path:
            self.load_pdf(Path(path))

    def _pick(self):
        sel = self.list.curselection()
        if sel:
            self.show(self.csv_files[sel[0]], select=False)

    def show(self, csv_path: Path, pdf: Path | None = None, select=True):
        """Shows a CSV (and its PDF, if known)."""
        csv_path = Path(csv_path)
        if select:
            if csv_path not in self.csv_files:
                self.csv_files.insert(0, csv_path)
                self.list.insert(0, csv_path.name)
            i = self.csv_files.index(csv_path)
            self.list.selection_clear(0, "end")
            self.list.selection_set(i)
            self.list.see(i)
        self.load_csv(csv_path)
        import bank_registry
        self.pages = bank_registry.rows_for_csv(csv_path.resolve())      # [(pdf, page)] per row
        known = next((p for p, _ in self.pages if p), None)
        pdf = pdf or known
        if pdf:
            self.load_pdf(Path(pdf), keep_pages=True)

    # ------------------------------------------------------------ CSV
    def load_csv(self, path: Path):
        import csv as csvmod
        self.table.delete(*self.table.get_children())
        try:
            text = path.read_bytes().decode("utf-8-sig", errors="replace")
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Cannot open {path.name}:\n{exc}")
            return
        rows = list(csvmod.reader(text.splitlines()))
        if rows and [c.strip().lower() for c in rows[0][:3]] == ["date", "description", "amount"]:
            rows = rows[1:]
        total = D(0)
        money_in = money_out = D(0)
        for n, row in enumerate(rows, start=1):
            row = (row + ["", "", ""])[:3]
            try:
                amount = D(row[2])
                total += amount
                money_in, money_out = (money_in + amount, money_out) if amount > 0 else (money_in, money_out + amount)
            except Exception:
                amount = None
            self.table.insert("", "end", iid=str(n), values=(n, row[0], row[2], row[1]),
                              tags=("neg",) if amount is not None and amount < 0 else ())
        self.info.set(f"{path.name}   ·   {len(rows)} rows   ·   in {money_in:,.2f}   ·   out {money_out:,.2f}"
                      f"   ·   net {total:,.2f}")

    def _row_selected(self):
        sel = self.table.selection()
        if sel and self.pages:
            i = int(sel[0]) - 1
            if not 0 <= i < len(self.pages):
                return
            pdf, page = self.pages[i]
            if pdf and pdf != self.pdf:
                self.load_pdf(pdf, keep_pages=True)
            if self.pdf and page:
                self.page = page
                self.render()

    # ------------------------------------------------------------ PDF
    def _placeholder(self):
        """Message in the PDF area while no PDF is shown (instead of an empty white box)."""
        if self.pdf:
            return
        self.canvas.delete("all")
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        image = theme.icon("big_document")
        if image is not None:
            self.canvas.create_image(w // 2, h // 2 - 30, image=image)
        self.canvas.create_text(w // 2, h // 2 + 16, text="Pick a CSV on the left", fill=theme.C["text"],
                                font=theme.FONTS["section"])
        self.canvas.create_text(w // 2, h // 2 + 40, text="Its PDF opens here, at the page of each row.",
                                fill=theme.C["muted"], font=theme.FONTS["small"])

    def load_pdf(self, path: Path, keep_pages=False):
        if not keep_pages:
            self.pages = []
        ready, _ = unlock_pdfs(self, [path])
        if not ready:
            return
        try:
            from bancos.comun import abrir_pdf
            with abrir_pdf(path, SESSION_PASSWORDS) as pdf:
                self.page_count = len(pdf.pages)
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Cannot open {path.name}:\n{exc}")
            return
        self.pdf, self.page = path, 1
        self.render()

    def go(self, step):
        if self.pdf and 1 <= self.page + step <= self.page_count:
            self.page += step
            self.render()

    def zoom_by(self, step):
        self.zoom = max(50, min(250, self.zoom + step))
        self.render()

    def render(self):
        if not self.pdf:
            return
        self.page_text.set(f"{self.pdf.name}   page {self.page} / {self.page_count}")
        self.canvas.delete("all")
        try:
            from PIL import ImageTk
            from bancos.comun import abrir_pdf
            with abrir_pdf(self.pdf, SESSION_PASSWORDS) as pdf:
                picture = pdf.pages[self.page - 1].to_image(resolution=int(72 * self.zoom / 100) + 30).original
            self.image = ImageTk.PhotoImage(picture)
            self.canvas.create_image(0, 0, image=self.image, anchor="nw")
            self.canvas.configure(scrollregion=(0, 0, picture.width, picture.height))
        except Exception as exc:     # no image support: show the text of the page instead
            try:
                from bancos.comun import abrir_pdf
                with abrir_pdf(self.pdf, SESSION_PASSWORDS) as pdf:
                    text = pdf.pages[self.page - 1].extract_text(layout=True) or ""
            except Exception:
                text = f"Cannot show this page ({type(exc).__name__})."
            self.canvas.create_text(8, 8, text=text, anchor="nw", font=theme.FONTS["mono"])
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self.canvas.yview_moveto(0)
