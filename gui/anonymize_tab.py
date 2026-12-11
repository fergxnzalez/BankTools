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

        drop = "Drop files to anonymize here" if DND_OK else "Choose the files to anonymize"
        zone = empty_state(self, "upload", drop, "Bank statements (PDF / CSV) or an Excel file. "
                           "The original is not changed; a ..._ANONYMOUS copy is created next to it.",
                           [("Bank statements...", self.run_statements, True), ("Excel file...", self.run_excel,
                                                                              False)])
        zone.pack(fill="both", expand=True)
        enable_drop(zone, self._run, (".pdf", ".csv", ".xls", ".xlsx"))
        for child in zone.winfo_children():
            enable_drop(child, self._run, (".pdf", ".csv", ".xls", ".xlsx"))
        bottom = ttk.Frame(self)
        bottom.pack(fill="x", pady=(12, 0))
        self.open_button = ttk.Button(bottom, text="Open folder", state="disabled",
                                      command=lambda: open_folder(self.last_output.parent))
        self.open_button.pack(side="right")
        ttk.Label(bottom, textvariable=self.status, wraplength=600, justify="left",
                  style="Status.TLabel").pack(side="left", fill="x", expand=True)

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
