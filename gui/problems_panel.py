"""Problems: every PDF that could not be converted (shown in the Banks tab)."""
from __future__ import annotations

from gui.common import *  # noqa: F401,F403


class ProblemsTab(ttk.Frame):
    """Every PDF that could not be converted, with the reason, until it converts correctly."""

    outer = None      # (main notebook, Banks page) - this panel is inside the Banks tab

    def show(self):
        if self.outer:
            self.outer[0].select(self.outer[1])
        if self.notebook is not None:
            self.notebook.select(self)

    def __init__(self, parent, notebook=None, banks=None, output_dir=lambda: DEFAULT_OUTPUT, on_change=None):
        super().__init__(parent, padding=(0, 4, 0, 0))
        import bank_registry
        self.reg, self.notebook, self.banks, self.output_dir = bank_registry, notebook, banks, output_dir
        self.on_change = on_change or (lambda: None)
        self.q: queue.Queue = queue.Queue()
        self.running = False
        self.items: dict = {}
        self.status = tk.StringVar()
        bottom = footer(self)
        heading(self, "Problems", "PDFs that could not be converted. They stay here until they convert.",
                "Reasons:\n- Bank / layout not recognised: no reader knows this PDF. Create one with Claude.\n"
                "- Does not add up: a reader read it but the balances do not match (wrong or missing rows). "
                "Fix the reader with Claude (the problem is filled in for you).\n"
                "- Could not be read: password, scanned PDF without text, or an error.\n\n"
                "Every reader that recognises a PDF is tried, so a new reader for another layout of the same "
                "bank never breaks the PDFs that already worked.\n\n"
                "After a new or fixed reader, 'Convert all again' re-converts every PDF of this list: the ones "
                "that work now leave the list.\n\nIf Claude cannot make a reader (even with Opus), send the "
                "anonymized copy of the PDF (Anonymize tab) to the developer.")
        self.footer_bar = bottom
        self.area = ttk.Frame(self)
        self.area.pack(fill="both", expand=True)
        self.list_card = card(self.area, padding=(8, 4, 4, 8), fill="both", expand=True)
        self.tree, frame = table(self.list_card, ("bank", "reason", "accounts", "date"), selectmode="extended",
                                 height=10)
        frame.pack(fill="both", expand=True)
        self.tree.heading("#0", text="PDF", anchor="w")
        for col, title, width in (("bank", "Bank", 160), ("reason", "Reason", 200), ("accounts", "Account", 140),
                                  ("date", "Date", 120)):
            self.tree.heading(col, text=title, anchor="w")
            self.tree.column(col, width=width, stretch=False)
        self.tree.column("#0", width=280, stretch=True)
        self.tree.tag_configure("reason", foreground=theme.C["danger"])
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.show_details())
        self.tree.bind("<Double-1>", lambda _e: self.claude())
        self.details_box, self.details = scrolled_text(self.area, 6)
        self.empty = empty_state(self.area, "ok", "No problems",
                                 "Every statement converted correctly. PDFs that cannot be converted appear here, "
                                 "with the reason, until they convert.", style="Success")

        ttk.Button(bottom, text="Fix with Claude...", command=self.claude, style="Accent.TButton").pack(side="left")
        ttk.Button(bottom, text="Convert again", command=self.retry_selected).pack(side="left", padx=(8, 0))
        ttk.Button(bottom, text="Convert all again", command=self.retry_all).pack(side="left", padx=(8, 0))
        more = [("Open PDF", self.open_pdf), ("Open errors file", self.open_errors), None,
                ("Remove from list", self.remove)]
        more_menu(bottom, more).pack(side="left", padx=(8, 0))
        ttk.Label(bottom, textvariable=self.status, style="Status.TLabel").pack(side="left", padx=12)
        context_menu(self.tree, [("Fix with Claude...", self.claude), ("Convert again", self.retry_selected),
                                 None] + more, before=select_row_under_mouse(self.tree))
        self.refresh()

    def refresh(self):
        self.tree.delete(*self.tree.get_children(""))
        self.items.clear()
        problems = self.reg.problems()
        for p in problems:
            iid = self.tree.insert("", "end", text=p["name"] + ("" if p["exists"] else "  (file moved?)"),
                                   values=(p.get("bank") or "-", p["reason"], ", ".join(p.get("accounts", [])) or "-",
                                           p["date"]))
            self.items[iid] = p
        self.status.set(f"{len(problems)} PDF(s) with problems" if problems else "No problems.")
        if problems and not bool(self.list_card.winfo_manager()):
            self.empty.pack_forget()
            self.list_card.pack(fill="both", expand=True)
            self.footer_bar.pack(side="bottom", fill="x", pady=(12, 0), before=self.area)
        elif not problems and not bool(self.empty.winfo_manager()):
            self.list_card.pack_forget()
            self.details_box.pack_forget()
            self.footer_bar.pack_forget()
            self.empty.pack(fill="both", expand=True)
        if self.notebook is not None:
            try:
                self.notebook.tab(self, text=f"Problems ({len(problems)})" if problems else "Problems")
                if self.outer:
                    self.outer[0].tab(self.outer[1], text=f"Banks ⚠ {len(problems)}" if problems else "Banks")
            except Exception:
                pass

    def _selected(self, one=False):
        chosen = [self.items[i] for i in self.tree.selection() if i in self.items]
        if not chosen:
            messagebox.showinfo(APP_NAME, "Select a PDF of the list first.")
        return chosen[:1] if one else chosen

    def show_details(self):
        chosen = [self.items[i] for i in self.tree.selection() if i in self.items]
        if chosen and not bool(self.details_box.winfo_manager()):
            self.details_box.pack(fill="x", pady=(12, 0))
        elif not chosen and bool(self.details_box.winfo_manager()):
            self.details_box.pack_forget()
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        if chosen:
            p = chosen[0]
            text = f"{p['name']}\n{p['pdf']}\n\n{p['reason']}\n\n{p.get('details', '')}"
            if p.get("claude"):
                text += f"\n\nLast Claude attempt: {p['claude']}"
            self.details.insert("end", text)
        self.details.configure(state="disabled")

    # ------------------------------------------------------------ actions
    def claude(self):
        chosen = self._selected(one=True)
        if not chosen or self.banks is None:
            return
        p = chosen[0]
        if not p["exists"]:
            messagebox.showinfo(APP_NAME, f"{p['name']} is not in its folder any more:\n{p['pdf']}")
            return
        import statements
        reader = next((r for r in self.reg.readers() if r["name"] == p.get("bank")), None)
        if p["reason"] == statements.DOES_NOT_ADD_UP and reader and not self.banks.cr.can_fix(reader["module"]):
            first = [l for l in p.get("details", "").splitlines() if l.strip() and not l.startswith("Account ")][:3]
            complaint = simpledialog.askstring(
                "Fix reader", f"{reader['name']} - {p['name']}\n\nWhat is wrong (in English). It is anonymized "
                "and you see it before anything is sent:", initialvalue="The statement does not add up: " +
                " ".join(first)[:300], parent=self)
            if complaint is None:
                return
            if messagebox.askyesno(APP_NAME, "Fix the existing reader?\n\nYes = fix "
                                   f"{reader['name']} (the current version is kept as a backup).\n"
                                   "No = create a NEW reader only for this layout (the existing one stays as it is)."):
                self.banks.start_for(Path(p["pdf"]), self.output_dir(), fix={"module": reader["module"],
                                                                            "complaint": complaint})
                return
        self.banks.start_for(Path(p["pdf"]), self.output_dir())

    def retry_selected(self):
        chosen = self._selected()
        if chosen:
            self._convert([Path(p["pdf"]) for p in chosen if p["exists"]])

    def retry_all(self):
        self._convert([Path(p["pdf"]) for p in self.reg.problems() if p["exists"]])

    def _convert(self, files):
        if self.running or not files:
            return
        ready, _ = unlock_pdfs(self, files)
        if not ready:
            return
        self.show()
        self.running = True
        self.status.set(f"Converting {len(ready)} PDF(s) again...")
        threading.Thread(target=self._work, args=(ready,), daemon=True).start()
        self.after(200, self._poll)

    def _work(self, files):
        lines = []
        try:
            import statements
            ok, bad = statements.convert(files, self.output_dir(), log=lines.append, passwords=SESSION_PASSWORDS,
                                         per_account=per_account_mode(), retry=True)
            self.q.put((ok, bad, lines))
        except Exception:
            self.q.put((0, len(files), lines + [traceback.format_exc()]))

    def _poll(self):
        try:
            ok, bad, lines = self.q.get_nowait()
        except queue.Empty:
            self.after(200, self._poll)
            return
        self.running = False
        self.refresh()
        self.on_change()
        messagebox.showinfo(APP_NAME, f"{ok} PDF(s) converted now, {bad} still with problems.\n\n"
                                      f"The CSV files are in {self.output_dir()} and in the Library.")

    def open_pdf(self):
        for p in self._selected(one=True):
            open_folder(p["pdf"])

    def open_errors(self):
        for p in self._selected(one=True):
            if p.get("errors_file") and Path(p["errors_file"]).exists():
                open_folder(p["errors_file"])
            else:
                messagebox.showinfo(APP_NAME, "There is no errors file for this PDF: the details are shown below "
                                              "the list.")

    def remove(self):
        chosen = self._selected()
        if chosen and messagebox.askyesno(APP_NAME, f"Remove {len(chosen)} PDF(s) from the list?\n"
                                                    "(Nothing is deleted from the computer.)"):
            for p in chosen:
                self.reg.clear_problem(Path(p["pdf"]))
            self.refresh()
