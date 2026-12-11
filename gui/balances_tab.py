"""Average balances tab: Excel -> average balances report."""
from __future__ import annotations

from gui.common import *  # noqa: F401,F403


class BalancesTab(ttk.Frame):
    GROUPS_FILE = HERE / "filter_groups.json"

    # ------------------------------------------------------------ filter groups
    def load_groups(self):
        try:
            data = json.loads(self.GROUPS_FILE.read_text(encoding="utf-8"))
            return [g for g in data if isinstance(g, dict)]
        except (OSError, ValueError, TypeError):
            return []

    def save_groups(self, groups):
        try:
            self.GROUPS_FILE.write_text(json.dumps(groups, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def current_groups(self):
        return [{'name': g['name'].get().strip(), 'filters': [v.get().strip() for _, v in g['filters']
                                                              if v.get().strip()]}
                for g in self.groups]

    def add_group(self, name="", filters=(), focus=False):
        group = {'name': tk.StringVar(value=name or f"Group {len(self.groups) + 1}"), 'filters': []}
        frame = ttk.Frame(self.groups_frame, style="Soft.TFrame", padding=12)
        frame.pack(fill="x", pady=(0, 8))
        head = ttk.Frame(frame, style="SoftPlain.TFrame")
        head.pack(fill="x")
        group['title'] = ttk.Label(head, text=f"Group {len(self.groups) + 1}", style="SoftTitle.TLabel")
        group['title'].pack(side="left", padx=(0, 12))
        ttk.Label(head, text="Sheet name", style="SoftMuted.TLabel").pack(side="left")
        ttk.Entry(head, textvariable=group['name'], width=30).pack(side="left", padx=6)
        ttk.Button(head, text="Remove group", command=lambda: self.remove_group(group),
                   style="Small.TButton").pack(side="right")
        group['frame'] = frame
        group['filters_frame'] = ttk.Frame(frame, style="SoftPlain.TFrame")
        group['filters_frame'].pack(fill="x", pady=(6, 0))
        ttk.Button(frame, text="+ Add filter", command=lambda: self.add_filter(group, focus=True),
                   style="Ghost.TButton").pack(anchor="w", pady=(4, 0))
        self.groups.append(group)
        for text in list(filters) or [""]:
            self.add_filter(group, text, focus=focus)

    def add_filter(self, group, text="", focus=False):
        var = tk.StringVar(value=text)
        row = ttk.Frame(group['filters_frame'], style="SoftPlain.TFrame")
        row.pack(fill="x", pady=2)
        ttk.Label(row, text="Contains", style="SoftMuted.TLabel", width=10).pack(side="left")
        entry = ttk.Entry(row, textvariable=var, width=40)
        entry.pack(side="left", padx=6)
        item = (row, var)
        ttk.Button(row, text="\u2715", command=lambda: self.remove_filter(group, item),
                   style="Icon.TButton").pack(side="left")
        group['filters'].append(item)
        if focus:
            entry.focus_set()

    def remove_filter(self, group, item):
        item[0].destroy()
        group['filters'].remove(item)

    def remove_group(self, group):
        group['frame'].destroy()
        self.groups.remove(group)
        for i, g in enumerate(self.groups, 1):
            g['title'].configure(text=f"Group {i}")

    def __init__(self, parent):
        super().__init__(parent, padding=14)
        import balances
        self.balances = balances
        self.books: dict = {}
        self.path = tk.StringVar()
        self.sheet = tk.StringVar()
        self.year = tk.StringVar(value="2022")
        self.status = tk.StringVar(value="Select the input Excel file.")
        bottom = footer(self)
        body = scrollable(self)

        heading(body, "Average balances", "Annual and quarterly average balances from an Excel file.",
                "Input: the accounting program export (Bank Account | Debit | Credit | Balance) or a "
                "table with Bank, Account, Currency, Date, Balance. The layout is detected automatically.\n\n"
                "EUR sheets: each balance is converted with the official rate of its movement date "
                "(USD: ECB, AED: CBUAE). Closing balances use the rate of 31 December.\n\n"
                "Filter groups: each group creates one sheet with the transactions whose "
                "'Account / Customer / Supplier' contains any of its filters.")

        source = card(body, "Input Excel", "accounting program export or a Bank / Account / Date / Balance table")
        line = row(source)
        image = theme.icon("big_excel")
        if image is not None:
            ttk.Label(line, image=image, style="Card.TLabel").pack(side="left", padx=(0, 14))
        texts = row(line, side="left", fill="x", expand=True)
        self.file_label = ttk.Label(texts, text="No file selected", style="Card.Bold.TLabel")
        self.file_label.pack(anchor="w")
        hint = "Drop the .xls / .xlsx file here, or select it." if DND_OK else "Select the .xls / .xlsx file."
        ttk.Label(texts, text=hint, style="Card.Muted.TLabel").pack(anchor="w")
        ttk.Button(line, text="Select Excel...", command=self.choose, style="Accent.TButton").pack(side="right")
        self.path.trace_add("write", lambda *_: self.file_label.configure(
            text=Path(self.path.get()).name if self.path.get() else "No file selected"))
        for widget in (source, line, texts):
            enable_drop(widget, lambda files: self.load_file(files[0]), (".xls", ".xlsx"))

        line = row(source, pady=(14, 0))
        ttk.Label(line, text="Input sheet", style="Card.Muted.TLabel").pack(side="left")
        self.sheetbox = ttk.Combobox(line, textvariable=self.sheet, state="readonly", width=32)
        self.sheetbox.pack(side="left", padx=(8, 24))
        ttk.Label(line, text="Year to analyse", style="Card.Muted.TLabel").pack(side="left")
        ttk.Entry(line, textvariable=self.year, width=8).pack(side="left", padx=8)

        self.opts = {k: tk.BooleanVar(value=v) for k, v in {
            'annual': True, 'quarter': True, 'closing': True, 'accounts': True, 'eur_daily': True,
            'detail': False}.items()}
        self.quarter_mode = tk.StringVar(value="all")
        box = card(body, "Include in the report", fill="x", pady=(12, 0))
        ttk.Checkbutton(box, text="Annual average balance", variable=self.opts['annual'],
                        style="Card.TCheckbutton").pack(anchor="w")
        qrow = row(box, anchor="w", fill="x")
        ttk.Checkbutton(qrow, text="Quarterly average balances:", variable=self.opts['quarter'],
                        style="Card.TCheckbutton").pack(side="left")
        ttk.Radiobutton(qrow, text="all quarters (Q1-Q4)", value="all", style="Card.TRadiobutton",
                        variable=self.quarter_mode).pack(side="left", padx=(8, 0))
        ttk.Radiobutton(qrow, text="only the last quarter (Q4)", value="last", style="Card.TRadiobutton",
                        variable=self.quarter_mode).pack(side="left", padx=(12, 0))
        for key, label in [('closing', 'Opening and closing balances'),
                           ('accounts', 'Detail by account (besides the summary by currency)'),
                           ('eur_daily', 'Sheets in EUR (official rate of each date)'),
                           ('detail', 'Detail of periods, days and balance x days')]:
            ttk.Checkbutton(box, text=label, variable=self.opts[key], style="Card.TCheckbutton").pack(anchor="w")

        fbox = card(body, "Filter groups", "one extra sheet per group", fill="x", pady=(12, 0))
        ttk.Button(fbox.head, text="+ Add filter group", style="Small.TButton",
                   command=lambda: self.add_group(focus=True)).pack(side="right")
        self.groups_frame = row(fbox)
        self.groups = []      # [{'frame', 'name': StringVar, 'filters_frame', 'filters': [(row, StringVar)]}]
        for saved in self.load_groups():
            self.add_group(saved.get('name', ''), saved.get('filters', []))

        import cbuae_rates
        self.cbuae = cbuae_rates
        ttk.Label(body, text=cbuae_rates.coverage(), style="Status.TLabel", wraplength=820,
                  justify="left").pack(anchor="w", pady=(10, 0))

        ttk.Button(bottom, text="Generate Excel report", command=self.generate,
                   style="Accent.TButton").pack(side="left")
        ttk.Button(bottom, text="Create input template", command=self.save_template).pack(side="left", padx=10)
        ttk.Label(bottom, textvariable=self.status, wraplength=560, style="Status.TLabel").pack(side="left", padx=6)

    def load_file(self, path):
        try:
            self.books = self.balances.read_excel(path)
            self.path.set(str(path))
            self.sheetbox["values"] = list(self.books)
            preferred = ("data", "datos", "movimientos", "transactions", "balances", "saldos")
            selected = next((n for n in self.books if self.balances.normalize(n) in preferred), None)
            if selected is None:            # the first sheet whose layout is recognised
                for name, rows in self.books.items():
                    try:
                        self.balances.parse_rows(rows)
                        selected = name
                        break
                    except Exception:
                        continue
            selected = selected or next(iter(self.books))
            self.sheet.set(selected)
            self.status.set("File loaded. Choose the options and generate the report.")
        except Exception as exc:
            messagebox.showerror("Cannot read the file", str(exc))

    def choose(self):
        path = filedialog.askopenfilename(filetypes=[("Excel", "*.xls *.xlsx")])
        if path:
            self.load_file(path)

    def generate(self):
        b = self.balances
        try:
            if not self.path.get():
                raise ValueError("Select an input file.")
            try:
                year = int(self.year.get())
            except ValueError:
                raise ValueError("Write the year as a number, e.g. 2022.")
            if not 1901 <= year <= 9998:
                raise ValueError("The year must be between 1901 and 9998.")
            options = {k: v.get() for k, v in self.opts.items()}
            options['quarter_mode'] = self.quarter_mode.get()
            if not any(options[k] for k in ('annual', 'quarter', 'closing')):
                raise ValueError("Select at least one measure: annual, quarterly or opening/closing balances.")
            records = b.parse_rows(self.books[self.sheet.get()])
            filters = self.current_groups()
            self.save_groups(filters)
            table = self.cbuae.load()
            rate = lambda currency, day: self.cbuae.eur_factor(table, currency, day)  # noqa: E731
            eur = rate if options.get('eur_daily') else None
            if b.last_warnings:
                shown = b.last_warnings[:10] + ([f"... and {len(b.last_warnings) - 10} more."]
                                                if len(b.last_warnings) > 10 else [])
                if not messagebox.askokcancel("Please check the input", "\n\n".join(shown)
                                              + "\n\nContinue and create the report anyway?"):
                    return
            try:
                sheets = b.calculate(records, year, options, eur=eur)
            except self.cbuae.RatesError as exc:
                raise ValueError(f"EUR sheet: {exc}")
            try:
                b.add_filter_sheets(sheets, records, year, filters, rate)
            except self.cbuae.RatesError as exc:
                raise ValueError(f"Filter sheets: {exc}")
            out = filedialog.asksaveasfilename(
                defaultextension=".xlsx", initialfile=f"Balances_{year}.xlsx",
                filetypes=[("Excel", "*.xlsx"), ("Excel 97-2003", "*.xls")])
            if not out:
                return
            if Path(out).resolve() == Path(self.path.get()).resolve():
                raise ValueError("Choose another name: the input file is never overwritten.")
            b.export_excel(out, sheets)
            self.status.set("Report saved: " + out)
            messagebox.showinfo("Report created", "File saved:\n" + out)
        except Exception as exc:
            messagebox.showerror("Please check the data", str(exc))

    def save_template(self):
        path = filedialog.asksaveasfilename(defaultextension=".xlsx", initialfile="Input_template.xlsx",
                                            filetypes=[("Excel", "*.xlsx")])
        if path:
            try:
                self.balances.template(path)
                messagebox.showinfo("Template", "Template saved.")
            except Exception as exc:
                messagebox.showerror("Error", str(exc))
