"""Menu bar: small tools that do not need a whole tab (on a Mac it is at the top of the screen)."""
from __future__ import annotations

from gui.common import *  # noqa: F401,F403

MOD = "Command" if sys.platform == "darwin" else "Control"
MOD_LABEL = "Cmd" if sys.platform == "darwin" else "Ctrl"


def build_menu(root, notebook, tabs: dict, update_bar=None):
    """tabs: {'convert', 'library', 'viewer', 'balances', 'banks', 'settings', 'problems'} -> widgets."""
    import library
    import updater
    from gui.anonymize_tab import open_window
    from gui.update_bar import install_zip

    def go(name):
        return lambda *_: notebook.select(tabs[name])

    bar = tk.Menu(root)

    file_menu = tk.Menu(bar, tearoff=0)
    file_menu.add_command(label="Add statements to convert...", accelerator=f"{MOD_LABEL}+O",
                          command=lambda *_: (notebook.select(tabs["convert"]), tabs["convert"].add_files()))
    file_menu.add_command(label="Open CSV in the Viewer...",
                          command=lambda *_: (notebook.select(tabs["viewer"]), tabs["viewer"].open_csv()))
    file_menu.add_separator()
    file_menu.add_command(label="Open output folder", command=lambda: open_folder(tabs["convert"]._output_dir()))
    file_menu.add_command(label="Open Library folder", command=lambda: open_folder(library.root()))
    file_menu.add_separator()
    file_menu.add_command(label="Quit", accelerator=f"{MOD_LABEL}+Q", command=root.destroy)
    bar.add_cascade(label="File", menu=file_menu)

    view_menu = tk.Menu(bar, tearoff=0)
    for i, (label, name) in enumerate((("Convert", "convert"), ("Library", "library"), ("Viewer", "viewer"),
                                       ("Average balances", "balances"), ("Banks", "banks"),
                                       ("Settings", "settings")), start=1):
        view_menu.add_command(label=label, accelerator=f"{MOD_LABEL}+{i}", command=go(name))
        root.bind_all(f"<{MOD}-Key-{i}>", go(name))
    view_menu.add_separator()
    view_menu.add_command(label="Problems", command=lambda: tabs["problems"].show())
    bar.add_cascade(label="View", menu=view_menu)

    tools = tk.Menu(bar, tearoff=0)
    tools.add_command(label="Anonymize a file...", command=lambda: open_window(root))
    tools.add_command(label="Convert the Problems again", command=lambda: tabs["problems"].retry_all())
    tools.add_separator()
    tools.add_command(label="Check for updates", command=lambda: update_bar.check(quiet=False) if update_bar else None)
    tools.add_command(label="Install update from ZIP...", command=lambda: install_zip(root))
    bar.add_cascade(label="Tools", menu=tools)

    help_menu = tk.Menu(bar, tearoff=0)
    help_menu.add_command(label="User guide", command=lambda: open_folder(HERE / "README.txt"))
    help_menu.add_command(label="What's new", command=lambda: open_folder(updater.RELEASES_PAGE))
    help_menu.add_separator()
    help_menu.add_command(label=f"About {APP_NAME}", command=lambda: messagebox.showinfo(
        f"About {APP_NAME}", f"{APP_NAME} {updater.current_version()}\n\nBank statements to CSV, Library, "
        "average balances and bank readers.\nEverything runs on this computer; Claude only receives anonymized "
        f"text.\n\nUpdates: {updater.RELEASES_PAGE}"))
    bar.add_cascade(label="Help", menu=help_menu)

    root.config(menu=bar)
    root.bind_all(f"<{MOD}-o>", lambda *_: (notebook.select(tabs["convert"]), tabs["convert"].add_files()))
    root.bind_all(f"<{MOD}-q>", lambda *_: root.destroy())
    return bar
