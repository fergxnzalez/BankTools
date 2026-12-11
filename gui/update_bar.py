"""Bottom bar: installed version, and "Update now" when GitHub has a newer version."""
from __future__ import annotations

from gui.common import *  # noqa: F401,F403


class UpdateBar(ttk.Frame):
    """Checks GitHub once when BankTools opens (quietly: without Internet nothing is shown)."""

    def __init__(self, parent, root, check=True):
        super().__init__(parent, padding=(10, 0, 10, 8))
        import updater
        self.updater, self.root = updater, root
        self.q: queue.Queue = queue.Queue()
        self.release = None
        self.text = tk.StringVar(value=f"{APP_NAME} {updater.current_version()}")
        ttk.Label(self, textvariable=self.text, style="Status.TLabel").pack(side="left")
        self.button = ttk.Button(self, text="Update now", command=self.update_now, style="Accent.TButton")
        self.notes = ttk.Button(self, text="What's new", command=self.show_notes)
        if enable_drop(self, lambda files: install_zip(self.root, files[0]), (".zip",)):
            pass
        if check:
            self.check(quiet=True)

    # ------------------------------------------------------------ check
    def check(self, quiet=False):
        threading.Thread(target=self._check, args=(quiet,), daemon=True).start()
        self.after(300, self._poll_check)

    def _check(self, quiet):
        try:
            self.q.put(("release", self.updater.update_available(), quiet))
        except Exception as exc:
            self.q.put(("error", str(exc), quiet))

    def _poll_check(self):
        try:
            kind, value, quiet = self.q.get_nowait()
        except queue.Empty:
            self.after(300, self._poll_check)
            return
        version = self.updater.current_version()
        if kind == "error":
            if not quiet:
                messagebox.showinfo(APP_NAME, f"Could not check for updates.\n\n{value}")
            return
        self.release = value
        if value is None:
            self.text.set(f"{APP_NAME} {version} - up to date")
            if not quiet:
                messagebox.showinfo(APP_NAME, f"{APP_NAME} {version} is the latest version.")
            return
        self.text.set(f"{APP_NAME} {version}  ·  version {value['version']} is available")
        self.button.configure(text=f"Update to {value['version']}")
        self.button.pack(side="right")
        if value.get("notes"):
            self.notes.pack(side="right", padx=8)
        if not quiet:
            self.update_now()

    def show_notes(self):
        if self.release:
            messagebox.showinfo(f"What's new in {self.release['version']}", self.release["notes"][:3000])

    # ------------------------------------------------------------ install
    def update_now(self):
        if not self.release:
            return
        old, new = self.updater.current_version(), self.release["version"]
        if not messagebox.askyesno("Update", f"Update {APP_NAME} from {old} to {new}?\n\n"
                                   "A backup of the current version is kept. Your banks (also the ones created "
                                   "with Claude), Library, results, API key and settings are not touched."):
            return
        self.button.configure(state="disabled")
        self.text.set(f"Downloading version {new}...")
        threading.Thread(target=self._install, daemon=True).start()
        self.after(300, self._poll_install)

    def _install(self):
        lines = []
        try:
            zip_path = self.updater.download_release(self.release)
            lines.append(f"Downloaded and checked: {zip_path.name}")
            version = self.updater.install_update(zip_path, log=lines.append)
            self.q.put(("ok", (version, lines)))
        except Exception as exc:
            self.q.put(("error", (str(exc), lines)))

    def _poll_install(self):
        try:
            kind, (value, lines) = self.q.get_nowait()
        except queue.Empty:
            self.after(300, self._poll_install)
            return
        self.button.configure(state="normal")
        finish_install(self.root, kind, value, lines, self.text)


def finish_install(root, kind, value, lines, status=None):
    import updater
    details = "\n".join(lines)
    if kind == "error":
        if status is not None:
            status.set(f"{APP_NAME} {updater.current_version()}")
        messagebox.showerror("The update was not installed", f"{value}\n\n{details}")
        return
    if status is not None:
        status.set(f"{APP_NAME} {value} installed - restart to use it")
    if messagebox.askyesno("Update installed", f"Version {value} installed.\n\n{details}\n\nRestart {APP_NAME} now?"):
        root.destroy()
        updater.restart()


def install_zip(root, path=None):
    """Install an update from a ZIP file (without Internet)."""
    import updater
    path = path or filedialog.askopenfilename(title="Select the BankTools update (ZIP)",
                                              filetypes=[("BankTools package", "*.zip")])
    if not path:
        return
    try:
        new, _ = updater.inspect_update(path)
    except Exception as exc:
        messagebox.showerror("Not a valid update", str(exc))
        return
    old = updater.current_version()
    if updater.version_tuple(new) > updater.version_tuple(old):
        question = f"Update {APP_NAME} from version {old} to {new}?"
    elif updater.version_tuple(new) == updater.version_tuple(old):
        question = f"Version {new} is already installed. Install it again?"
    else:
        question = f"The ZIP has an OLDER version ({new}) than the installed one ({old}). Go back to it?"
    if not messagebox.askyesno("Install update", question + "\n\nA backup of the current version is kept. "
                               "Your banks, Library, results and settings are not touched."):
        return
    lines = []
    try:
        version = updater.install_update(path, log=lines.append)
    except Exception as exc:
        finish_install(root, "error", str(exc), lines)
        return
    finish_install(root, "ok", version, lines)
