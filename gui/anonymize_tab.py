"""Anonymize window: safe copy of a statement or an Excel file."""
from __future__ import annotations

from gui.common import *  # noqa: F401,F403


class AnonymizeTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=14)
        self.status = tk.StringVar(value="")
        self.last_output: Path | None = None
        heading(self, "Anonymize files", "Safe copy (..._ANONYMOUS) to share a new layout without real data.",
                "Kept: layout, generic words (Date, Balance...), the shape of dates and amounts.\n"
                "Changed: amounts are random, dates keep year and month, names and other words become "
                "XXXX, long numbers become XXXX.\n\n"
                "PDF → .txt, bank CSV → .csv, Excel → .xlsx. The original is not changed.\n\n"
                "Check the copy before sending it. Words that are not sensitive can be added to "
                "allowed_words.txt.")

        row = ttk.Frame(self)
        row.pack(fill="x")
        zone = drop_zone(self, "Drop files to anonymize here (PDF, CSV, Excel)", self._run,
                         (".pdf", ".csv", ".xls", ".xlsx"))
        if zone:
            zone.pack(fill="x", pady=(0, 10), before=row)
        ttk.Button(row, text="Bank statements (PDF / CSV)...", command=self.run_statements,
                   style="Accent.TButton").pack(side="left")
        ttk.Button(row, text="Excel file...", command=self.run_excel).pack(side="left", padx=10)
        self.open_button = ttk.Button(row, text="Open folder", state="disabled",
                                      command=lambda: open_folder(self.last_output.parent))
        self.open_button.pack(side="left")
        ttk.Label(self, textvariable=self.status, wraplength=860, justify="left",
                  style="Status.TLabel").pack(anchor="w", pady=12)

    def run_statements(self):
        self._run(filedialog.askopenfilenames(
            title="Select bank statements to anonymize",
            filetypes=[("Bank statements", "*.pdf *.csv"), ("PDF", "*.pdf"), ("CSV", "*.csv")]))

    def run_excel(self):
        path = filedialog.askopenfilename(filetypes=[("Excel", "*.xls *.xlsx")])
        self._run([path] if path else [])

    def _run(self, paths):
        if not paths:
            return
        from anonymize import anonymize_any
        paths, skipped = unlock_pdfs(self, paths)
        done, failed = [], [f"{name}: skipped (no password given)." for name in skipped]
        self.config(cursor="watch")
        self.update_idletasks()
        try:
            for path in paths:
                try:
                    self.last_output = anonymize_any(path, SESSION_PASSWORDS)
                    done.append(self.last_output)
                except Exception as exc:
                    failed.append(f"{Path(path).name}: {exc}")
        finally:
            self.config(cursor="")
        if done:
            self.open_button.configure(state="normal")
        lines = [f"Created: {p}" for p in done] + [f"NOT anonymized: {f}" for f in failed]
        self.status.set("\n".join(lines))
        if failed:
            messagebox.showerror("Some files could not be anonymized", "\n\n".join(lines))
        else:
            messagebox.showinfo(APP_NAME, f"{len(done)} anonymized copy(ies) created next to the "
                                          "original(s).\n\nOpen them and check them before sending them.")


def open_window(parent):
    """The anonymizer in its own window (Tools > Anonymize a file...)."""
    win = tk.Toplevel(parent)
    win.title("Anonymize a file")
    win.geometry("820x600")
    win.configure(background=theme.C["bg"])
    AnonymizeTab(win).pack(fill="both", expand=True)
    win.transient(parent.winfo_toplevel())
    return win
