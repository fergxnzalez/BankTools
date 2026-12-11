"""Banks tab: problems, readers, ticks, create / fix readers with Claude."""
from __future__ import annotations

from gui.common import *  # noqa: F401,F403


class BanksTab(ttk.Frame):
    """Banks that BankTools can read, the client's ticks, and Claude to create / fix readers.
    Claude only ever receives anonymized text."""

    outer = None      # (main notebook, Banks page) - this panel is inside the Banks tab

    def show(self):
        if self.outer:
            self.outer[0].select(self.outer[1])
        if self.notebook is not None:
            self.notebook.select(self)

    def __init__(self, parent, notebook=None, viewer=None):
        super().__init__(parent, padding=(0, 4, 0, 0))
        import bank_registry
        import claude_reader
        self.cr, self.reg, self.notebook, self.viewer = claude_reader, bank_registry, notebook, viewer
        self.q: queue.Queue = queue.Queue()
        self.running = False
        self.output = DEFAULT_OUTPUT
        self.items: dict = {}
        self.problems_tab = None
        self._last = None
        self.level_used = None
        bottom = footer(self)
        heading(self, "Bank readers", "Banks BankTools can read. Click ☐ to tick what you have checked.",
                "Working: tick a bank when its statements convert correctly.\n"
                "Checked: tick an account when you have compared its CSV with the PDF (Viewer).\n\n"
                "Fix with Claude: when a bank converts wrongly. Choose the bank, a PDF and write what is "
                "wrong. Only an ANONYMIZED copy of the PDF text is sent, you see it first, and the new "
                "reader is tested on the real PDF here. The previous version is kept: 'Restore previous' "
                "puts it back.\n\nUnknown bank: when a PDF is not recognised in 'Bank statements → CSV', "
                "BankTools offers to create its reader the same way.")

        self.log_box, self.log_text = scrolled_text(self, 6)
        self.tree_card = card(self, padding=(8, 4, 4, 8), fill="both", expand=True)
        self.tree, frame = table(self.tree_card, ("tick", "info"), height=12)
        frame.pack(fill="both", expand=True)
        self.tree.heading("#0", text="Bank / account", anchor="w")
        self.tree.heading("tick", text="OK")
        self.tree.heading("info", text="", anchor="w")
        self.tree.column("#0", width=330)
        self.tree.column("tick", width=50, anchor="center", stretch=False)
        self.tree.column("info", width=360)
        self.tree.bind("<ButtonRelease-1>", self._click)
        self.tree.bind("<Double-1>", lambda _e: self.open_viewer())

        self.button = ttk.Button(bottom, text="Fix with Claude...", command=self.fix, style="Accent.TButton")
        self.button.pack(side="left")
        ttk.Button(bottom, text="Open in Viewer", command=self.open_viewer).pack(side="left", padx=(8, 0))
        more = [("Restore previous version", self.restore), ("Refresh", self.refresh)]
        more_menu(bottom, more).pack(side="left", padx=(8, 0))
        context_menu(self.tree, [("Fix with Claude...", self.fix), ("Open in Viewer", self.open_viewer), None] + more,
                     before=select_row_under_mouse(self.tree))
        self.refresh()

    # ------------------------------------------------------------ list
    def refresh(self):
        import bancos
        bancos.recargar()
        open_banks = {self.items[i][1]["name"] for i in self.tree.get_children() if i in self.items
                      and self.tree.item(i, "open")}
        self.tree.delete(*self.tree.get_children())
        self.items.clear()
        for r in self.reg.readers():
            tick = "☑" if r["working"] else "☐"
            n_ok = sum(1 for a in r["accounts"] if a.get("checked"))
            info = r["kind"] + (f"   ·   {len(r['accounts'])} account(s), {n_ok} checked" if r["accounts"] else "")
            iid = self.tree.insert("", "end", text=r["name"], values=(tick, info), open=r["name"] in open_banks)
            self.items[iid] = ("bank", r)
            for a in r["accounts"]:
                state = "converted" if a.get("ok") else "did NOT add up"
                sub = self.tree.insert(iid, "end", text=a["account"],
                                       values=("☑" if a.get("checked") else "☐",
                                               f"last {state} {a.get('last', '')}   ·   {Path(a.get('pdf', '')).name}"))
                self.items[sub] = ("account", {**a, "reader": r})

    def _click(self, event):
        if self.tree.identify_column(event.x) != "#1":
            return
        iid = self.tree.identify_row(event.y)
        if iid not in self.items:
            return
        kind, data = self.items[iid]
        if kind == "bank":
            self.reg.set_working(data["name"], not data["working"])
        else:
            self.reg.set_checked(data["bank"], data["account"], not data.get("checked"))
        self.refresh()

    def _selected(self):
        sel = self.tree.selection()
        return self.items.get(sel[0]) if sel else None

    def _selected_reader(self):
        item = self._selected()
        if not item:
            messagebox.showinfo(APP_NAME, "Select a bank (or one of its accounts) first.")
            return None, None
        kind, data = item
        return (data, None) if kind == "bank" else (data["reader"], data)

    def anonymize(self):
        """Safe copy of a statement or an Excel file, e.g. to send a new layout to the developer."""
        from gui.anonymize_tab import open_window
        open_window(self)

    def open_viewer(self):
        item = self._selected()
        if not item or item[0] != "account" or self.viewer is None:
            return
        data = item[1]
        if not data.get("csv") or not Path(data["csv"]).exists():
            messagebox.showinfo(APP_NAME, "This account has no CSV yet (it did not add up). "
                                          "See its _ERRORS.txt file in the output folder.")
            return
        self.viewer.show(Path(data["csv"]), Path(data["pdf"]) if Path(data.get("pdf", "")).exists() else None)
        if self.notebook is not None:
            (self.outer[0] if self.outer else self.notebook).select(self.viewer)

    def restore(self):
        reader, _ = self._selected_reader()
        if not reader:
            return
        if not reader["can_restore"]:
            messagebox.showinfo(APP_NAME, f"There is no previous version of {reader['name']}.")
            return
        if not messagebox.askyesno(APP_NAME, f"Go back to the previous version of {reader['name']}?\n"
                                             "The current one is kept in custom_readers/backups."):
            return
        try:
            msg = self.reg.restore_previous(reader["file"])
        except Exception as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return
        self.log(f"{reader['name']}: {msg}")
        self.refresh()

    # ------------------------------------------------------------ Claude
    def log(self, line):
        if not self.log_box.winfo_manager():        # the log appears when there is something to show
            self.log_box.pack(fill="x", side="bottom", pady=(12, 0), before=self.tree_card)
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _key(self):
        key = self.cr.load_key()
        problem = self.cr.key_problem(key)
        if problem:
            messagebox.showinfo(APP_NAME, problem if key else "First save the Anthropic API key in the Claude tab.")
            return None
        return key

    def fix(self):
        if self.running:
            return
        reader, account = self._selected_reader()
        if not reader:
            return
        why_not = self.cr.can_fix(reader["module"])
        if why_not:
            messagebox.showinfo(APP_NAME, why_not)
            return
        pdf = Path(account["pdf"]) if account and Path(account.get("pdf", "")).exists() else None
        if pdf is None or not messagebox.askyesno(APP_NAME, f"Use this PDF?\n{pdf.name}"):
            chosen = filedialog.askopenfilename(title=f"PDF of {reader['name']} that converts wrongly",
                                                filetypes=[("PDF", "*.pdf")])
            if not chosen:
                return
            pdf = Path(chosen)
        complaint = simpledialog.askstring(
            "What is wrong?", f"{reader['name']} - {pdf.name}\n\nDescribe the problem in English, "
            "e.g. 'a transaction is missing', 'wrong sign', 'description cut':", parent=self)
        if complaint is None:
            return
        self.start_for(pdf, fix={"module": reader["module"], "complaint": complaint})

    def start_for(self, path: Path, output=None, fix=None):
        """Creates (or, with fix, corrects) a reader with Claude for this PDF."""
        if self.running:
            return
        if output:
            self.output = Path(output)
        self.show()
        key = self._key()
        if not key:
            return
        ready, _ = unlock_pdfs(self, [path])
        if not ready:
            return
        try:
            self.config(cursor="watch")
            self.update_idletasks()
            real, anon_lines, anon, issues = self.cr.prepare(path, SESSION_PASSWORDS)
        except Exception as exc:
            messagebox.showerror("Nothing was sent", str(exc))
            return
        finally:
            self.config(cursor="")
        shown = "\n".join(anon_lines)
        if fix:
            fix = dict(fix, complaint=self.cr.prepare_complaint(fix.get("complaint", ""), anon))
            shown = self.cr.COMPLAINT_PREFIX + fix["complaint"] + "\n" + shown
        reviewed = self._review(shown, "\n".join(real), path.name)
        if reviewed is None:
            self.log(f"Cancelled: nothing was sent for {path.name}.")
            return
        text, approved, level = reviewed
        lines = text.split("\n")
        if fix:
            first = lines[0] if lines else ""
            fix["complaint"] = first[len(self.cr.COMPLAINT_PREFIX):] if first.startswith(self.cr.COMPLAINT_PREFIX) \
                else ""
            lines = lines[1:] if first.startswith(self.cr.COMPLAINT_PREFIX) else lines
        self.log(f"--- {path.name}" + (f"  (fixing {fix['module'].NOMBRE})" if fix else ""))
        self._last = (path, real, lines, anon, key, approved, fix)
        self._run(level)

    def _run(self, level):
        """Sends the reviewed request (again, with another model if asked)."""
        self.running = True
        self.button.configure(state="disabled")
        self.level_used = level
        path, real, lines, anon, key, approved, fix = self._last
        threading.Thread(target=self._work, args=(path, real, lines, anon, key, level, approved, fix),
                         daemon=True).start()
        self.after(300, self._poll)

    def _review(self, text, original, name):
        """Shows exactly what Claude will receive, highlights what does not look anonymized and lets
        the person mask it, edit the text, or mark it as not sensitive.
        Returns (text to send, approved items) or None if cancelled."""
        cr = self.cr
        win = tk.Toplevel(self)
        win.title(f"Review before sending - {name}")
        win.geometry("1180x720")
        win.configure(background=theme.C["bg"])
        result = {"value": None}
        approved: set = set()
        info = tk.StringVar()
        ttk.Label(win, padding=(12, 10, 12, 4), wraplength=1140, justify="left", text=(
            "This is ALL that Claude will receive (plus anonymized error reports). "
            "The PDF itself is not sent. You can edit the text.")).pack(anchor="w")
        ttk.Label(win, textvariable=info, padding=(12, 0, 12, 6), style="Status.TLabel").pack(anchor="w")
        body = ttk.Frame(win, padding=(12, 0, 12, 0))
        body.pack(fill="both", expand=True)
        box, view = scrolled_text(body, 28)
        box.pack(side="left", fill="both", expand=True)
        view.configure(state="normal", wrap="none")
        view.insert("1.0", text)
        view.tag_configure("issue", background="#FFE58F", foreground="#5A3E00")
        side = card(body, "Not anonymized", padding=12, side="left", fill="y", padx=(10, 0))
        items = tk.Listbox(side, width=30, height=18, selectmode="extended")
        theme.style_text(items)
        items.pack(fill="y", expand=True)
        current: list = []

        def refresh():
            nonlocal current
            content = view.get("1.0", "end-1c")
            current = cr.find_unsafe(content, original, approved=approved)
            items.delete(0, "end")
            view.tag_remove("issue", "1.0", "end")
            for it in current:
                items.insert("end", f"{it['item']}   ({it['count']}x, {it['kind']})")
                start = "1.0"
                while True:
                    pos = view.search(it["item"], start, stopindex="end")
                    if not pos:
                        break
                    end = f"{pos}+{len(it['item'])}c"
                    view.tag_add("issue", pos, end)
                    start = end
            if current:
                info.set(f"{len(current)} item(s) do not look anonymized (highlighted). Mask them, edit the "
                         "text, or mark them as not sensitive if they are harmless.")
                view.see(view.tag_ranges("issue")[0]) if view.tag_ranges("issue") else None
            else:
                info.set("Everything looks anonymized." + (f" {len(approved)} item(s) marked as not "
                                                           "sensitive will be sent as they are." if approved else ""))

        def selected():
            return [current[i]["item"] for i in items.curselection()] or \
                   ([current[0]["item"]] if len(current) == 1 else [])

        def do_mask(which):
            content = view.get("1.0", "end-1c")
            for item in which:
                content = cr.mask_in_text(content, item)
            view.delete("1.0", "end")
            view.insert("1.0", content)
            refresh()

        def do_approve():
            approved.update(selected())
            refresh()

        remember = tk.BooleanVar(value=False)
        ttk.Button(side, text="Mask selected", command=lambda: do_mask(selected())).pack(fill="x", pady=(8, 2))
        ttk.Button(side, text="Not sensitive (send as is)", command=do_approve).pack(fill="x", pady=2)
        ttk.Button(side, text="Mask all", command=lambda: do_mask([c["item"] for c in current])).pack(fill="x", pady=2)
        ttk.Button(side, text="Check again", command=refresh).pack(fill="x", pady=2)
        ttk.Checkbutton(side, style="Card.TCheckbutton", text="Remember 'not sensitive' words\nfor next time",
                        variable=remember).pack(anchor="w", pady=(10, 0))

        def send():
            refresh()
            if current:
                listed = "\n".join(f"  {c['item']} ({c['count']}x)" for c in current[:15])
                more = f"\n  ... and {len(current) - 15} more" if len(current) > 15 else ""
                if not messagebox.askyesno("Send anyway?", f"These {len(current)} item(s) will be sent "
                                           f"to Claude AS THEY ARE:\n\n{listed}{more}\n\nSend anyway?", parent=win):
                    return
                approved.update(c["item"] for c in current)
            if remember.get():
                cr.remember_allowed(approved)
            result["value"] = (view.get("1.0", "end-1c"), set(approved), level_key())
            try:
                cr.save_level(level_key())        # the next time the same model is proposed
            except Exception:
                pass
            win.destroy()

        buttons = ttk.Frame(win, padding=12)
        buttons.pack(fill="x")
        labels = cr.LEVEL_LABELS
        level = tk.StringVar(value=labels.get(getattr(self, "next_level", None) or cr.load_level(),  # last used
                                              labels[cr.DEFAULT_LEVEL]))
        self.next_level = None
        ttk.Label(buttons, text="Model:").pack(side="left")
        ttk.Combobox(buttons, textvariable=level, state="readonly", width=46,
                     values=list(labels.values())).pack(side="left", padx=6)

        def level_key():
            return next((k for k, v in labels.items() if v == level.get()), cr.DEFAULT_LEVEL)
        ttk.Button(buttons, text="Send to Claude", command=send, style="Accent.TButton").pack(side="right")
        ttk.Button(buttons, text="Cancel", command=win.destroy).pack(side="right", padx=8)
        refresh()
        win.transient(self.winfo_toplevel())
        win.grab_set()
        self.wait_window(win)
        return result["value"]

    def _work(self, path, real, anon_lines, anon, key, level=None, approved=(), fix=None):
        try:
            target, _ = self.cr.generate_reader(path, real, anon_lines, anon, key, level=level, approved=approved,
                                                fix=fix, log=lambda s: self.q.put(("log", s)))
            self.q.put(("ok", (path, target)))
        except Exception as exc:
            self.q.put(("error", str(exc)))

    def _poll(self):
        try:
            while True:
                kind, value = self.q.get_nowait()
                if kind == "log":
                    self.log(value)
                    continue
                self.running = False
                self.button.configure(state="normal")
                if kind == "error":
                    self.log(f"Stopped: {value}")
                    path = self._last[0]
                    self.reg.note_claude(path, f"No reader ({self.cr.LEVEL_LABELS.get(self.level_used, '')}): "
                                               f"{value}")
                    if self.problems_tab is not None:
                        self.problems_tab.refresh()
                    if self.level_used != "maximum" and messagebox.askyesno(
                            "No reader saved", f"{value}\n\nTry again with Maximum - Opus (more capable, more "
                            "expensive)? The same anonymized text is sent."):
                        self.log("Trying again with Maximum - Opus...")
                        self._run("maximum")
                        return
                    if self.level_used == "maximum":
                        messagebox.showerror("No reader saved", f"{value}\n\nThe PDF stays in the Problems tab. "
                                             "Send its anonymized copy (Anonymize tab) to the developer.")
                else:
                    self._done(*value)
                return
        except queue.Empty:
            self.after(300, self._poll)

    def _done(self, path, target):
        self.refresh()
        self.reg.note_claude(path, f"Reader saved: custom_readers/{target.name}")
        if self.problems_tab is not None:
            n = len([p for p in self.reg.problems() if p["exists"]])
            if messagebox.askyesno("Reader saved", f"Reader saved: custom_readers/{target.name}\n"
                                   "It worked on the real PDF on this computer.\n\n"
                                   f"Convert again the {n} PDF(s) of the Problems tab now? (The new reader may "
                                   "also fix other PDFs of the same layout.)"):
                self.problems_tab.retry_all()
            return
        if messagebox.askyesno("Reader saved", f"Reader saved: custom_readers/{target.name}\n"
                               f"Convert {path.name} now (CSV in {self.output})?"):
            import statements
            ok, bad = statements.convert([path], self.output, log=self.log, passwords=SESSION_PASSWORDS,
                                         per_account=per_account_mode())
            self.refresh()
            messagebox.showinfo(APP_NAME, f"{ok} file(s) converted, {bad} with problems.")
