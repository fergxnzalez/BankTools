"""Settings tab: Claude API key, updates and Library folder."""
from __future__ import annotations

from gui.common import *  # noqa: F401,F403
from gui.update_bar import install_zip


class SettingsTab(ttk.Frame):

    def __init__(self, parent, root=None, update_bar=None, library_tab=None):
        super().__init__(parent, padding=14)
        import claude_reader
        import library
        import updater
        self.cr, self.lib, self.updater = claude_reader, library, updater
        self.root_window, self.update_bar, self.library_tab = root, update_bar, library_tab
        self.key = tk.StringVar()
        self.key_status = tk.StringVar()
        self.lib_path = tk.StringVar()
        body = scrollable(self)
        heading(body, "Settings", "Claude API key, updates and where the Library is kept.",
                "Claude API key: used only to create or fix bank readers (Banks tab). It is saved only on this "
                "computer and never included in updates.\n\nUpdates: new versions are published on GitHub. "
                f"BankTools checks when it opens and shows 'Update to ...' at the bottom. Updating keeps "
                "everything of this computer: banks created with Claude, Library, results, API key, settings.\n\n"
                "Library folder: where the statements and CSV files are archived (it can be moved, e.g. to "
                "Documents or a shared drive).")

        box = card(body, "Claude API key", "only used to create or fix bank readers")
        line = row(box)
        ttk.Entry(line, textvariable=self.key, show="*").pack(side="left", fill="x", expand=True)
        ttk.Button(line, text="Save key", command=self.save_key, style="Accent.TButton").pack(side="left", padx=8)
        ttk.Button(line, text="Test key", command=self.test_key).pack(side="left")
        ttk.Label(box, textvariable=self.key_status, style="Card.Muted.TLabel").pack(anchor="w", pady=(8, 0))
        self._show_key_status()

        box = card(body, "Updates", fill="x", pady=(12, 0))
        line = row(box)
        ttk.Label(line, text=f"{APP_NAME} {updater.current_version()} installed", style="Card.Bold.TLabel").pack(
            side="left")
        ttk.Button(line, text="Check for updates", command=self.check, style="Accent.TButton").pack(side="right")
        line = row(box, pady=(10, 0))
        ttk.Button(line, text="Install update from ZIP...", command=lambda: install_zip(self.root_window),
                   style="Small.TButton").pack(side="left")
        ttk.Button(line, text="Releases page", command=lambda: open_folder(updater.RELEASES_PAGE),
                   style="Small.TButton").pack(side="left", padx=8)

        box = card(body, "Library folder", "where statements and CSV files are archived", fill="x", pady=(12, 0))
        line = row(box)
        ttk.Label(line, textvariable=self.lib_path, style="Card.TLabel").pack(side="left", fill="x", expand=True)
        ttk.Button(line, text="Open", command=lambda: open_folder(self.lib.root())).pack(side="left", padx=8)
        ttk.Button(line, text="Move...", command=self.move_library).pack(side="left")
        self.lib_path.set(str(self.lib.root()))

        box = card(body, "Window", "this is the classic window", fill="x", pady=(12, 0))
        line = row(box)
        ttk.Label(line, text="BankTools 3 has a new window. It opens when BankTools starts, unless the classic "
                             "one was chosen.", style="Card.Muted.TLabel", wraplength=620,
                  justify="left").pack(side="left", fill="x", expand=True)
        ttk.Button(line, text="Use the new window", command=self.use_new_window).pack(side="left", padx=8)

    def use_new_window(self):
        (HERE / "interface_tk.txt").unlink(missing_ok=True)
        (HERE / ".web_install_tried").unlink(missing_ok=True)     # try to install pywebview again
        try:
            import webview  # noqa: F401
            ready = True
        except Exception:
            ready = False
        if ready:
            messagebox.showinfo(APP_NAME, "The new window opens the next time BankTools starts.")
        else:
            messagebox.showinfo(APP_NAME, "The new window needs the pywebview library. BankTools installs it "
                                          "(Internet needed) and uses the new window from the next start. If it "
                                          "cannot be installed, the classic window keeps opening.")

    # ------------------------------------------------------------ key
    def _show_key_status(self):
        key = self.cr.load_key()
        self.key_status.set(f"Saved key: ...{key[-4:]}" if key else "No key saved")

    def save_key(self):
        try:
            self.cr.save_key(self.key.get())
            self.key.set("")
            self._show_key_status()
        except Exception as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return
        self.test_key(saved=True)

    def test_key(self, saved=False):
        first = "API key saved on this computer.\n\n" if saved else ""
        try:
            messagebox.showinfo(APP_NAME, first + self.cr.test_key())
        except Exception as exc:
            messagebox.showerror(APP_NAME, first + str(exc))

    # ------------------------------------------------------------ updates / library
    def check(self):
        if self.update_bar is not None:
            self.update_bar.check(quiet=False)

    def move_library(self):
        folder = filedialog.askdirectory(title="Folder for the Library (it will be moved there)")
        if not folder:
            return
        target = Path(folder) / "BankTools Library" if any(Path(folder).iterdir()) else Path(folder)
        if not messagebox.askyesno(APP_NAME, f"Move the Library to:\n{target}?"):
            return
        try:
            messagebox.showinfo(APP_NAME, self.lib.set_root(target))
        except Exception as exc:
            messagebox.showerror(APP_NAME, str(exc))
        self.lib_path.set(str(self.lib.root()))
        if self.library_tab is not None:
            self.library_tab.refresh()
