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

        box = ttk.LabelFrame(body, text="Claude API key", padding=8)
        box.pack(fill="x")
        ttk.Entry(box, textvariable=self.key, show="*").pack(side="left", fill="x", expand=True)
        ttk.Button(box, text="Save key", command=self.save_key).pack(side="left", padx=6)
        ttk.Button(box, text="Test key", command=self.test_key).pack(side="left", padx=(0, 6))
        ttk.Label(box, textvariable=self.key_status).pack(side="left")
        self._show_key_status()

        box = ttk.LabelFrame(body, text="Updates", padding=8)
        box.pack(fill="x", pady=(10, 0))
        ttk.Label(box, text=f"Installed: {APP_NAME} {updater.current_version()}").pack(side="left")
        ttk.Button(box, text="Check for updates", command=self.check).pack(side="left", padx=10)
        ttk.Button(box, text="Install update from ZIP...", command=lambda: install_zip(self.root_window)).pack(
            side="left")
        ttk.Button(box, text="Releases page", command=lambda: open_folder(updater.RELEASES_PAGE)).pack(
            side="left", padx=10)

        box = ttk.LabelFrame(body, text="Library folder", padding=8)
        box.pack(fill="x", pady=(10, 0))
        ttk.Label(box, textvariable=self.lib_path).pack(side="left", fill="x", expand=True)
        ttk.Button(box, text="Open", command=lambda: open_folder(self.lib.root())).pack(side="left", padx=6)
        ttk.Button(box, text="Move...", command=self.move_library).pack(side="left")
        self.lib_path.set(str(self.lib.root()))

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
