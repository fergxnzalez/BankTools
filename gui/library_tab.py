"""Library tab: every statement and CSV by bank, account, year and month."""
from __future__ import annotations

from gui.common import *  # noqa: F401,F403


class LibraryTab(ttk.Frame):
    """Every converted statement and its CSV, by bank, account, year and month."""

    GROUPS = {"Bank › Account › Year › Month": "bank", "Year › Month › Bank › Account": "year",
              "Tag › Bank › Account › Year › Month": "tag"}

    def __init__(self, parent, notebook=None, viewer=None):
        super().__init__(parent, padding=14)
        import library
        self.lib, self.notebook, self.viewer = library, notebook, viewer
        self.nodes: dict = {}
        self.group = tk.StringVar(value=next(iter(self.GROUPS)))
        self.order = tk.StringVar(value="Newest first")
        self.search = tk.StringVar()
        self.status = tk.StringVar()
        self.sort_col, self.sort_rev = None, False
        bottom = footer(self)
        heading(self, "Library", "All statements and CSV files by bank, account, year and month.",
                "Every converted statement is kept here. "
                "A statement that covers several months is split by month. Converting the same PDF again "
                "replaces it (no duplicates).\n\n"
                "Export for Sage: select an account, a year, some months (Ctrl / Cmd + click selects several) "
                "or a whole bank, and press Export: you get ONE CSV per account, sorted by date.\n\n"
                "Tags...: your own labels (e.g. 'Client X', 'Pending'); view the library grouped by tag. "
                "Write '-Pending' to remove a tag.\n"
                "Sage ✓: marks the selected months as imported in Sage (column Sage), so nothing is imported "
                "twice. After 'Export for Sage' BankTools offers to mark them.\n"
                "Click a column title to sort by it (click again to reverse).\n\n"
                "Rename account: give an account a clearer name, or move a statement whose account was not "
                "identified to the right account (write the same name to join them). BankTools remembers it.\n\n"
                "The files are real folders: 'Show in folder' opens them. Settings > Library folder moves "
                "the library (e.g. to Documents or a shared drive).")

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 10))
        ttk.Label(bar, text="Search", style="Muted.TLabel").pack(side="left", padx=(0, 8))
        entry = ttk.Entry(bar, textvariable=self.search, width=28)
        entry.pack(side="left")
        entry.bind("<KeyRelease>", lambda _e: self.refresh())
        box = ttk.Combobox(bar, textvariable=self.order, state="readonly", width=13,
                           values=["Newest first", "Oldest first"])
        box.pack(side="right")
        box.bind("<<ComboboxSelected>>", lambda _e: self.refresh())
        box = ttk.Combobox(bar, textvariable=self.group, state="readonly", width=30, values=list(self.GROUPS))
        box.pack(side="right", padx=8)
        box.bind("<<ComboboxSelected>>", lambda _e: self.refresh())
        ttk.Label(bar, text="Group by", style="Muted.TLabel").pack(side="right")

        holder = ttk.Frame(self)
        holder.pack(fill="both", expand=True)
        self.table_card = card(holder, padding=(8, 4, 4, 8), fill="both", expand=True)
        self.tree, _frame = table(self.table_card, ("rows", "net", "period", "sage", "tags", "check"),
                                  selectmode="extended")
        _frame.pack(fill="both", expand=True)
        self.tree.heading("#0", text="Name", anchor="w", command=lambda: self.sort_by("#0"))
        for col, title, width, anchor in (("rows", "Rows", 60, "e"), ("net", "Net", 115, "e"),
                                          ("period", "Dates", 185, "w"), ("sage", "Sage", 80, "center"),
                                          ("tags", "Tags", 130, "w"), ("check", "Check", 210, "w")):
            self.tree.heading(col, text=title, anchor=anchor, command=lambda c=col: self.sort_by(c))
            self.tree.column(col, width=width, anchor=anchor, stretch=False)
        self.tree.column("#0", width=330, stretch=True)
        self.tree.tag_configure("warn", foreground=theme.C["warning"])
        self.tree.bind("<Double-1>", lambda _e: self.open_viewer())
        self.empty = empty_state(holder, "document", "Your Library is empty",
                                 "Every statement you convert is kept here, by bank, account, year and month.")
        ttk.Label(self, textvariable=self.status, style="Status.TLabel").pack(anchor="w", pady=(8, 0))

        ttk.Button(bottom, text="Export for Sage...", command=self.export, style="Accent.TButton").pack(side="left")
        ttk.Button(bottom, text="Open in Viewer", command=self.open_viewer).pack(side="left", padx=(8, 0))
        ttk.Button(bottom, text="Imported in Sage ✓ / ✗", command=self.toggle_sage).pack(side="left", padx=(8, 0))
        more = [("Show in folder", self.show_folder), ("Tags...", self.tags), ("Rename account...", self.rename),
                None, ("Remove", self.remove)]
        more_menu(bottom, more).pack(side="left", padx=(8, 0))
        context_menu(self.tree, [("Open in Viewer", self.open_viewer), ("Export for Sage...", self.export),
                                 ("Imported in Sage ✓ / ✗", self.toggle_sage), None] + more,
                     before=select_row_under_mouse(self.tree))
        self.refresh()

    # ------------------------------------------------------------ tree
    def refresh(self):
        opened = {self._path_key(self.nodes[i][0]) for i in self.tree.get_children("") if i in self.nodes
                  and self.tree.item(i, "open")}
        self.tree.delete(*self.tree.get_children(""))
        self.nodes.clear()
        data = self.lib.tree(self.GROUPS.get(self.group.get(), "bank"), self.order.get() == "Newest first",
                             self.search.get())
        import bank_registry
        problems = bank_registry.problems()
        # whole accounts (for the Check column), from ONE read of the index (2.2.1)
        everything = self.lib.entries()
        position = {e["id"]: i for i, e in enumerate(everything)}
        self._by_account = {}
        for e in everything:
            self._by_account.setdefault((e["bank"], e["account"]), []).append(e)

        def entries_of(key, children):
            """Same as library.select(key) (index order), without reading the index again."""
            if self.search.get().strip():           # hidden entries of the node count too
                return [e for e in everything if self.lib._matches(e, key)]
            return sorted(self.lib.leaves(children), key=lambda e: position.get(e["id"], 0))

        def add(parent, items):
            nodes = []
            for label, key, children in items:
                chosen = [key] if not children else entries_of(key, children)
                info = {"#0": label.lower(), "rows": sum(e["rows"] for e in chosen),
                        "net": sum(D(e["net"]) for e in chosen), "period": min(e["first"] for e in chosen),
                        "last": max(e["last"] for e in chosen),
                        "sage": sum(1 for e in chosen if e.get("sage")) / len(chosen),
                        "tags": ", ".join(sorted({t for e in chosen for t in e.get("tags", [])}))}
                info["check"] = self._check(key, chosen, children, problems)
                nodes.append((label, key, children, chosen, info))
            if self.sort_col:
                nodes.sort(key=lambda n: n[4][self.sort_col], reverse=self.sort_rev)
            for label, key, children, chosen, info in nodes:
                period = (f"{dt.date.fromisoformat(info['period']):%d/%m/%Y} – "
                          f"{dt.date.fromisoformat(info['last']):%d/%m/%Y}")
                done = sum(1 for e in chosen if e.get("sage"))
                sage = (f"✓ {chosen[0]['sage']}" if chosen[0].get("sage") else "") if not children else \
                    ("✓ all" if done == len(chosen) else f"{done}/{len(chosen)}" if done else "")
                iid = self.tree.insert(parent, "end", text=label,
                                       values=(info["rows"], f"{info['net']:,.2f}", period, sage, info["tags"],
                                               info["check"]),
                                       open=(parent == "" and self._path_key(key) in opened) or bool(self.search.get()))
                self.nodes[iid] = (key, chosen)
                add(iid, children)
        add("", data)
        self.status.set(self.lib.summary())
        self._layout(bool(data) or bool(self.search.get()))

    def _layout(self, has_data):
        """Empty library -> friendly message; Tags / Check columns only when something is in them."""
        if has_data and not bool(self.table_card.winfo_manager()):
            self.empty.pack_forget()
            self.table_card.pack(fill="both", expand=True)
        elif not has_data and not bool(self.empty.winfo_manager()):
            self.table_card.pack_forget()
            self.empty.pack(fill="both", expand=True)
        used = {"tags": False, "check": False}

        def scan(parent):
            for iid in self.tree.get_children(parent):
                values = self.tree.item(iid, "values")
                used["tags"] |= bool(values[4])
                used["check"] |= bool(values[5])
                if values[5]:
                    self.tree.item(iid, tags=("warn",))
                scan(iid)
        scan("")
        self.tree.configure(displaycolumns=[c for c in ("rows", "net", "period", "sage", "tags", "check")
                                            if c not in used or used[c]])

    def _check(self, key, chosen, children, problems) -> str:
        """Warnings of an account: months missing between its first and last month, and PDFs of that
        account in the Problems tab. Shown on account lines (and counted on bank lines)."""
        if not children or not isinstance(key, dict):
            return ""
        accounts = {(e["bank"], e["account"]) for e in chosen}
        warnings = []
        for bank, account in accounts:
            entries = [e for e in chosen if e["bank"] == bank and e["account"] == account]
            if "account" in key and "year" not in key and "month" not in key:
                entries = self._by_account.get((bank, account), entries)
            gap = self.lib.missing_months(entries) if "month" not in key else []
            failed = [p for p in problems if p.get("bank") == bank and account in p.get("accounts", [])]
            if gap or failed:
                warnings.append((account, gap, failed))
        if not warnings:
            return ""
        if len(accounts) > 1:
            return f"⚠ {len(warnings)} account(s) to check"
        _, gap, failed = warnings[0]
        parts = []
        if failed:
            parts.append(f"{len(failed)} PDF(s) in Problems")
        if gap:
            parts.append("missing " + ", ".join(gap[:3]) + (" ..." if len(gap) > 3 else ""))
        return "⚠ " + "; ".join(parts)

    def sort_by(self, col):
        self.sort_rev = not self.sort_rev if self.sort_col == col else col in ("rows", "net", "period")
        self.sort_col = col
        self.refresh()

    @staticmethod
    def _path_key(key):
        return json.dumps(key, sort_keys=True, default=str) if not (isinstance(key, dict) and "sha1" in key) \
            else key["id"]

    def _chosen(self) -> list:
        seen, out = set(), []
        for iid in self.tree.selection():
            for e in self.nodes.get(iid, (None, []))[1]:
                if e["id"] not in seen:
                    seen.add(e["id"])
                    out.append(e)
        if not out:
            messagebox.showinfo(APP_NAME, "Select an account, a year, a month or a statement first.")
        return out

    # ------------------------------------------------------------ actions
    def export(self):
        chosen = self._chosen()
        if not chosen:
            return
        folder = filedialog.askdirectory(title="Save the CSV files (one per account) in")
        if not folder:
            return
        try:
            done = self.lib.export(chosen, Path(folder))
        except Exception as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return
        lines = [f"{d['file'].name}: {d['rows']} rows, {d['from']:%d/%m/%Y} – {d['to']:%d/%m/%Y}" for d in done]
        warn = [f"{d['file'].name}: {d['repeated']} row(s) appear in two statements (same period twice?)."
                for d in done if d["repeated"]]
        if messagebox.askyesno(APP_NAME, f"{len(done)} file(s), one per account:\n\n" + "\n".join(lines) +
                               ("\n\nCheck:\n" + "\n".join(warn) if warn else "") +
                               f"\n\nMark these {len(chosen)} month file(s) as imported in Sage?"):
            self.lib.set_sage(chosen, True)
            self.refresh()
        open_folder(folder)

    def toggle_sage(self):
        chosen = self._chosen()
        if not chosen:
            return
        imported = not all(e.get("sage") for e in chosen)
        self.lib.set_sage(chosen, imported)
        self.status.set(f"{len(chosen)} month file(s) marked as {'imported' if imported else 'NOT imported'} in Sage.")
        self.refresh()

    def tags(self):
        chosen = self._chosen()
        if not chosen:
            return
        existing = self.lib.all_tags()
        current = sorted({t for e in chosen for t in e.get("tags", [])})
        text = simpledialog.askstring(
            "Tags", f"{len(chosen)} month file(s). Tags now: {', '.join(current) or '-'}\n\n"
            "Add tags (separated by commas). To remove one, write it with '-' (e.g. -Pending)." +
            (f"\nExisting tags: {', '.join(existing)}" if existing else ""), parent=self)
        if not text:
            return
        parts = [p.strip() for p in text.split(",") if p.strip()]
        add = [p for p in parts if not p.startswith("-")]
        drop = [p[1:].strip() for p in parts if p.startswith("-")]
        if add:
            self.lib.set_tags(chosen, add, "add")
        if drop:
            self.lib.set_tags(chosen, drop, "remove")
        self.refresh()

    def open_viewer(self):
        if self.viewer is None:
            return
        chosen = self._chosen()
        if not chosen:
            return
        accounts = {(e["bank"], e["account"]) for e in chosen}
        if len(accounts) > 1:
            messagebox.showinfo(APP_NAME, "Select one account (or part of it) to open it in the Viewer.")
            return
        root = self.lib.root()
        if len(chosen) == 1:
            e = chosen[0]
            import bank_registry
            bank_registry.remember_rows((root / e["csv"]).resolve(), [(root / e["pdf"], p) for p in e["pages"]])
            self.viewer.show(root / e["csv"], root / e["pdf"])
        else:
            [d] = self.lib.export(chosen, root / "_views")
            self.viewer.show(d["file"])
        if self.notebook is not None:
            self.notebook.select(self.viewer)

    def show_folder(self):
        chosen = self._chosen()
        if chosen:
            open_folder((self.lib.root() / chosen[0]["csv"]).parent)

    def rename(self):
        chosen = self._chosen()
        if not chosen:
            return
        accounts = {(e["bank"], e["account"]) for e in chosen}
        if len(accounts) > 1:
            messagebox.showinfo(APP_NAME, "Select statements of one account only.")
            return
        bank, account = accounts.pop()
        whole = len(chosen) == len(self.lib.select({"bank": bank, "account": account}))
        others = sorted(a for b, a in self.lib.accounts() if b == bank and a != account)
        prompt = (f"{bank}\n{'Account' if whole else f'{len(chosen)} month(s) of'}: {account}\n\n"
                  "New account name (an existing name joins them):" +
                  (f"\nExisting: {', '.join(others)}" if others else ""))
        new = simpledialog.askstring("Rename account", prompt, initialvalue=account, parent=self)
        if not new or new.strip() == account:
            return
        try:
            n = self.lib.rename_account(bank, account, new, None if whole else chosen)
        except Exception as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return
        self.status.set(f"{n} month file(s) moved to {new.strip()}.")
        self.refresh()

    def remove(self):
        chosen = self._chosen()
        if not chosen:
            return
        if not messagebox.askyesno(APP_NAME, f"Remove {len(chosen)} month file(s) from the Library?\n"
                                             "(The original PDFs you converted are not touched.)"):
            return
        self.lib.remove(chosen)
        self.refresh()
