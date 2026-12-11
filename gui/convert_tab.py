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

        heading(self, "Bank statements → CSV", "PDF or bank CSV → CSV for the accounting program.",
                "Output: Date, Description, Amount.\n"
                "One CSV per account: every statement of the same account in this conversion is joined into "
                "ONE file sorted by date (BANK_ACCOUNT_from_to.csv) - one import in Sage per account. "
                "Statements whose account number cannot be read keep their own CSV.\n"
                "Every statement and its CSV are also stored by bank, account, year and month "
                "(Library tab).\n\n"
                "If a statement does not add up, no CSV is created and NAME_ERRORS.txt explains why.\n\n"
                "Unknown bank: BankTools offers to create its reader with Claude (only an anonymized "
                "copy is sent, and you see it first).\n\nThe list of banks is in the Banks tab.")

        files_box = ttk.LabelFrame(self, text="Files to convert", padding=8)
        files_box.pack(fill="both", expand=False)
        zone = drop_zone(files_box, "Drop bank statements (PDF / CSV) or whole folders here",
                         self._add, (".pdf", ".csv"))
        if zone:
            zone.pack(fill="x", pady=(0, 8))
        inner = ttk.Frame(files_box)
        inner.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(inner, height=5, selectmode="extended")
        theme.style_text(self.listbox)
        enable_drop(self.listbox, self._add, (".pdf", ".csv"))
        bar = ttk.Scrollbar(inner, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=bar.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        bar.pack(side="left", fill="y")
        buttons = ttk.Frame(inner)
        buttons.pack(side="left", fill="y", padx=(8, 0))
        for label, command in (("Add files...", self.add_files), ("Add folder...", self.add_folder),
                               ("Remove selected", self.remove_selected), ("Clear list", self.clear)):
            ttk.Button(buttons, text=label, command=command, width=18).pack(pady=2)

        out_box = ttk.LabelFrame(self, text="Save the CSV files in", padding=8)
        out_box.pack(fill="x", pady=8)
        ttk.Entry(out_box, textvariable=self.output, state="readonly").pack(side="left", fill="x", expand=True)
        ttk.Button(out_box, text="Change...", command=self.choose_output).pack(side="left", padx=6)
        ttk.Button(out_box, text="Open folder", command=lambda: open_folder(self._output_dir())).pack(side="left")
        import library
        self.library = library
        self.per_account = tk.StringVar(value="statement" if MODE_FILE.exists() and
                                        MODE_FILE.read_text(encoding="utf-8").strip() == "statement" else "account")
        mode = ttk.Frame(self)
        mode.pack(fill="x", pady=(0, 6))
        ttk.Radiobutton(mode, text="One CSV per account (for Sage)", value="account", variable=self.per_account,
                        command=self._save_mode).pack(side="left")
        ttk.Radiobutton(mode, text="One CSV per statement", value="statement", variable=self.per_account,
                        command=self._save_mode).pack(side="left", padx=12)
        ttk.Label(mode, text="Every statement is also kept in the Library.", style="Muted.TLabel").pack(
            side="left", padx=12)

        actions = bottom
        self.convert_button = ttk.Button(actions, text="Convert", command=self.start, style="Accent.TButton")
        self.convert_button.pack(side="left")
        ttk.Button(actions, text="View results", command=self.view_results).pack(side="left", padx=(8, 0))
        self.progress = ttk.Progressbar(actions, mode="indeterminate", length=180)
        self.progress.pack(side="left", padx=12)
        ttk.Label(actions, textvariable=self.status, style="Status.TLabel").pack(side="left")

        log_box, self.log_text = scrolled_text(self, 6)
        log_box.pack(fill="both", expand=True, pady=(4, 0))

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
            if p.suffix.lower() in (".pdf", ".csv") and not archivo_oculto(p) and p.resolve() not in known:
                self.files.append(p)
                known.add(p.resolve())
                self.listbox.insert("end", str(p))
        self.status.set(f"{len(self.files)} file(s) ready.")

    def add_files(self):
        self._add(filedialog.askopenfilenames(
            title="Select bank statements",
            filetypes=[("Bank statements", "*.pdf *.csv"), ("PDF", "*.pdf"), ("CSV", "*.csv")]))

    def add_folder(self):
        folder = filedialog.askdirectory(title="Select a folder with bank statements")
        if folder:
            self._add(sorted(Path(folder).iterdir()))

    def remove_selected(self):
        for index in reversed(self.listbox.curselection()):
            self.listbox.delete(index)
            del self.files[index]
        self.status.set(f"{len(self.files)} file(s) ready.")

    def clear(self):
        self.listbox.delete(0, "end")
        self.files.clear()
        self.status.set("Add the bank statements you want to convert.")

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
            messagebox.showinfo(APP_NAME, "Add at least one PDF or CSV file first.")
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
        self.progress.start(12)
        self.status.set("Converting... (scanned statements can take a while)")
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        for name in skipped:
            self.log(f"[SKIPPED] {name}: no password given.")
        threading.Thread(target=self._work, args=(files, output, list(SESSION_PASSWORDS)), daemon=True).start()
        self.after(150, self._poll)

    def _work(self, files, output, passwords=()):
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
                                             per_account=self.per_account.get() == "account",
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
