"""Convert tab: bank statements (PDF / bank CSV) -> CSV for the accounting program."""
from __future__ import annotations

from gui.common import *  # noqa: F401,F403


class StatementsTab(ttk.Frame):
    def __init__(self, parent, claude_tab=None):
        super().__init__(parent, padding=14)
        self.claude_tab = claude_tab
        self.viewer = self.notebook = self.library_tab = self.problems_tab = None
        self.files: list[Path] = []
        self.output = tk.StringVar(value=str(DEFAULT_OUTPUT))
        self.status = tk.StringVar(value="Add the bank statements you want to convert.")
        self.q: queue.Queue = queue.Queue()
        self.running = False
        bottom = footer(self)

        heading(self, "Convert statements", "Bank statement PDFs or bank CSVs → CSV for your accounting program.",
                "Output: Date, Description, Amount.\n"
                "One CSV per account: every statement of the same account in this conversion is joined into "
                "ONE file sorted by date (BANK_ACCOUNT_from_to.csv) - one import in Sage per account. "
                "Statements whose account number cannot be read keep their own CSV.\n"
                "Every statement and its CSV are also stored by bank, account, year and month "
                "(Library).\n\n"
                "If a statement does not add up, no CSV is created and NAME_ERRORS.txt explains why.\n\n"
                "Unknown bank: BankTools offers to create its reader with Claude (only an anonymized "
                "copy is sent, and you see it first).\n\nThe list of banks is in Banks > Readers.")
        import library
        self.library = library
        self.per_account = tk.StringVar(value="statement" if MODE_FILE.exists() and
                                        MODE_FILE.read_text(encoding="utf-8").strip() == "statement" else "account")

        # ---- options (bottom of the page, above the buttons)
        options = card(self, padding=(16, 12), side="bottom", fill="x", pady=(12, 0))
        line = row(options)
        ttk.Label(line, text="Save the CSV files in", style="Card.Bold.TLabel").pack(side="left")
        ttk.Label(line, textvariable=self.output, style="Card.Muted.TLabel").pack(side="left", padx=(10, 0))
        ttk.Button(line, text="Open", command=lambda: open_folder(self._output_dir()),
                   style="Small.TButton").pack(side="right")
        ttk.Button(line, text="Change...", command=self.choose_output, style="Small.TButton").pack(
            side="right", padx=(0, 6))
        line = row(options, pady=(8, 0), fill="x")
        ttk.Radiobutton(line, text="One CSV per account (for Sage)", value="account", variable=self.per_account,
                        command=self._save_mode, style="Card.TRadiobutton").pack(side="left")
        ttk.Radiobutton(line, text="One CSV per statement", value="statement", variable=self.per_account,
                        command=self._save_mode, style="Card.TRadiobutton").pack(side="left", padx=16)
        ttk.Label(line, text="Every statement is also kept in the Library.", style="Card.Status.TLabel").pack(
            side="right")

        # ---- log (hidden until something is converted)
        self.log_box, self.log_text = scrolled_text(self, 7)
        self.log_shown = False

        # ---- files: a big drop area while empty, the list when there are files
        self.files_area = ttk.Frame(self)
        self.files_area.pack(fill="both", expand=True)
        drop = "Drop your bank statements here" if DND_OK else "Add your bank statements"
        self.empty = empty_state(self.files_area, "upload", drop,
                                 "PDF or bank CSV files, or a whole folder. Banks, months and years can be mixed.",
                                 [("Add files...", self.add_files, True), ("Add folder...", self.add_folder, False)])
        self._drop_on(self.empty)
        self.list_card = ttk.Frame(self.files_area, style="Card.TFrame", padding=16)
        head = row(self.list_card, pady=(0, 8))
        self.count = tk.StringVar()
        ttk.Label(head, text="Statements to convert", style="Card.Section.TLabel").pack(side="left")
        ttk.Label(head, textvariable=self.count, style="Card.Muted.TLabel").pack(side="left", padx=(10, 0))
        ttk.Button(head, text="Clear", command=self.clear, style="Small.TButton").pack(side="right")
        ttk.Button(head, text="Remove selected", command=self.remove_selected, style="Small.TButton").pack(
            side="right", padx=(0, 6))
        ttk.Button(head, text="Add folder...", command=self.add_folder, style="Small.TButton").pack(
            side="right", padx=(0, 6))
        ttk.Button(head, text="+ Add files...", command=self.add_files, style="Small.TButton").pack(
            side="right", padx=(0, 6))
        inner = row(self.list_card, fill="both", expand=True)
        self.listbox = tk.Listbox(inner, height=5, selectmode="extended")
        theme.style_text(self.listbox)
        self.listbox.configure(font=theme.FONTS["base"])
        bar = ttk.Scrollbar(inner, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=bar.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        bar.pack(side="left", fill="y")
        self._drop_on(self.list_card)
        enable_drop(self.listbox, self._add, (".pdf", ".csv", ".xls", ".xlsx"))
        context_menu(self.listbox, [("Remove selected", self.remove_selected), ("Clear list", self.clear)])
        self._show_files()

        # ---- buttons
        actions = bottom
        self.convert_button = ttk.Button(actions, text="Convert", command=self.start, style="Accent.TButton")
        self.convert_button.pack(side="left")
        ttk.Button(actions, text="View results", command=self.view_results).pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(actions, mode="indeterminate", length=160)
        ttk.Label(actions, textvariable=self.status, style="Status.TLabel").pack(side="left", padx=12)
        self.details_button = ttk.Button(actions, text="Show details", style="Ghost.TButton",
                                         command=self.toggle_log)
        self.details_button.pack(side="right")

    def _drop_on(self, widget):
        """The whole area (and what is inside) accepts dropped files."""
        enable_drop(widget, self._add, (".pdf", ".csv", ".xls", ".xlsx"))
        for child in widget.winfo_children():
            self._drop_on(child)

    def _show_files(self):
        """Empty list -> big drop area; files -> the list."""
        n = len(self.files)
        self.count.set(f"{n} file(s)")
        if n and not bool(self.list_card.winfo_manager()):
            self.empty.pack_forget()
            self.list_card.pack(fill="both", expand=True)
        elif not n and not bool(self.empty.winfo_manager()):
            self.list_card.pack_forget()
            self.empty.pack(fill="both", expand=True)

    def toggle_log(self, show=None):
        show = (not self.log_shown) if show is None else show
        if show and not self.log_shown:
            self.log_box.pack(fill="both", expand=False, side="bottom", pady=(12, 0), before=self.files_area)
        elif not show and self.log_shown:
            self.log_box.pack_forget()
        self.log_shown = show
        self.details_button.configure(text="Hide details" if show else "Show details")

    def _save_mode(self):
        try:
            MODE_FILE.write_text(self.per_account.get(), encoding="utf-8")
        except OSError:
            pass

    def view_results(self):
        viewer = getattr(self, "viewer", None)
        if viewer is not None:
            viewer.refresh()
            self.notebook.select(viewer)

    # --------------------------------------------------------------- file list
    def _add(self, paths):
        known = {p.resolve() for p in self.files}
        for p in paths:
            p = Path(p)
            if p.suffix.lower() in (".pdf", ".csv", ".xls", ".xlsx") and not archivo_oculto(p) and p.resolve() not in known:
                self.files.append(p)
                known.add(p.resolve())
                self.listbox.insert("end", f"  {p.name}      \u2014  {p.parent}")
        self.status.set(f"{len(self.files)} file(s) ready.")
        self._show_files()

    def add_files(self):
        self._add(filedialog.askopenfilenames(
            title="Select bank statements",
            filetypes=[("Bank statements", "*.pdf *.csv *.xls *.xlsx"), ("PDF", "*.pdf"), ("CSV", "*.csv"),
                       ("Excel", "*.xls *.xlsx")]))

    def add_folder(self):
        folder = filedialog.askdirectory(title="Select a folder with bank statements")
        if folder:
            self._add(sorted(Path(folder).iterdir()))

    def remove_selected(self):
        for index in reversed(self.listbox.curselection()):
            self.listbox.delete(index)
            del self.files[index]
        self.status.set(f"{len(self.files)} file(s) ready.")
        self._show_files()

    def clear(self):
        self.listbox.delete(0, "end")
        self.files.clear()
        self.status.set("Add the bank statements you want to convert.")
        self._show_files()

    def choose_output(self):
        folder = filedialog.askdirectory(title="Folder for the CSV files")
        if folder:
            self.output.set(folder)

    def _output_dir(self):
        path = Path(self.output.get())
        path.mkdir(parents=True, exist_ok=True)
        return path

    # --------------------------------------------------------------- running
    def log(self, line):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def start(self):
        if self.running:
            return
        if not self.files:
            messagebox.showinfo(APP_NAME, "Add at least one PDF, CSV or Excel file first.")
            return
        try:
            output = self._output_dir()
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Cannot use that output folder:\n{exc}")
            return
        files, skipped = unlock_pdfs(self, self.files)
        self.skipped = skipped
        if not files:
            messagebox.showinfo(APP_NAME, "Nothing to convert: all files were skipped.")
            return
        self.running = True
        self.convert_button.configure(state="disabled")
        self.progress.pack(side="left", padx=(12, 0), after=self.convert_button.master.winfo_children()[1])
        self.progress.start(12)
        self.toggle_log(True)
        self.status.set("Converting... (scanned statements can take a while)")
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        for name in skipped:
            self.log(f"[SKIPPED] {name}: no password given.")
        threading.Thread(target=self._work, args=(files, output, list(SESSION_PASSWORDS),
                                                  self.per_account.get() == "account"), daemon=True).start()
        self.after(150, self._poll)

    def _work(self, files, output, passwords=(), per_account=True):
        writer = QueueWriter(self.q)
        self.failed = []
        try:
            try:
                import statements
            except ModuleNotFoundError as exc:
                self.q.put(("log", f"PDF support is not installed ({exc.name} is missing).\n"
                                   "Average balances and Anonymize Excel work without it. To read bank "
                                   "statements, run the installer again (see README: PDF support)."))
                self.q.put(("done", (0, len(files))))
                return
            with contextlib.redirect_stdout(writer):
                ok, bad = statements.convert(files, output, log=print, passwords=passwords,
                                             per_account=per_account,
                                             failed=self.failed)
            writer.flush()
            self.q.put(("done", (ok, bad + len(self.skipped))))
        except Exception:
            writer.flush()
            self.q.put(("log", traceback.format_exc()))
            self.q.put(("done", None))

    def _poll(self):
        try:
            while True:
                kind, value = self.q.get_nowait()
                if kind == "log":
                    self.log(value)
                else:
                    self._finished(value)
                    return
        except queue.Empty:
            pass
        self.after(150, self._poll)

    def _finished(self, result):
        self.running = False
        self.progress.stop()
        self.progress.pack_forget()
        self.convert_button.configure(state="normal")
        if result is None:
            self.status.set("Stopped by an unexpected error (see the log).")
            messagebox.showerror(APP_NAME, "The conversion stopped because of an unexpected error. "
                                           "See the log for details.")
            return
        ok, bad = result
        self.status.set(f"Finished: {ok} correct, {bad} with problems.")
        if getattr(self, "library_tab", None) is not None:
            self.library_tab.refresh()
        if getattr(self, "problems_tab", None) is not None:
            self.problems_tab.refresh()
        if getattr(self, "viewer", None) is not None:
            self.viewer.refresh()
        pdfs = [f for f in getattr(self, "failed", []) if f.suffix.lower() == ".pdf"]
        self._summary_dialog(ok, bad, pdfs)

    def _summary_dialog(self, ok, bad, pdfs):
        """End of the conversion: what happened + Library / output folder / Close."""
        files = [l for l in self.log_text.get("1.0", "end").splitlines() if "[ACCOUNT FILE]" in l]
        text = f"{ok} file(s) converted" + (f", {bad} with problems (see the log and the _ERRORS.txt files)."
                                            if bad else ".")
        if files:
            text += f"\n\n{len(files)} CSV file(s), one per account."
        if bad:
            text += (f"\n\n{bad} PDF(s) could not be converted. They are listed in the Problems tab (always "
                     "available) with the reason; from there Claude can create or fix the reader.")
        incomplete = [l for l in files if "INCOMPLETE" in l]
        if incomplete:
            text += (f"\n\n{len(incomplete)} account file(s) are INCOMPLETE (name ends in _INCOMPLETE): a "
                     "statement of that account is in the Problems tab. Do not import them in Sage yet.")
        win = tk.Toplevel(self)
        win.title("Conversion finished")
        win.configure(background=theme.C["bg"])
        win.resizable(False, False)
        ttk.Label(win, text="Conversion finished", style="Title.TLabel", padding=(16, 14, 16, 4)).pack(anchor="w")
        ttk.Label(win, text=text, wraplength=460, justify="left", padding=(16, 0, 16, 12)).pack(anchor="w")
        row = ttk.Frame(win, padding=(16, 0, 16, 16))
        row.pack(fill="x")

        def go(action):
            win.destroy()
            action()

        def library():
            if self.library_tab is not None and self.notebook is not None:
                self.library_tab.refresh()
                self.notebook.select(self.library_tab)

        buttons = [("Open Library", library, "Accent.TButton"),
                   ("Open output folder", lambda: open_folder(self._output_dir()), None)]
        if bad and self.problems_tab is not None:
            def problems():
                self.problems_tab.refresh()
                self.problems_tab.show()
            buttons.insert(0, ("Show problems", problems, None))
        buttons.append(("Close", lambda: None, None))
        for label, action, style in buttons:
            ttk.Button(row, text=label, command=lambda a=action: go(a),
                       **({"style": style} if style else {})).pack(side="left", padx=(0, 8))
        win.transient(self.winfo_toplevel())
        win.grab_set()
