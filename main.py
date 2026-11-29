#!/usr/bin/env python3
# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""sk_files without Nemo: the same SKAI panel in a window of its own.

    python3 main.py [FOLDER or FILE]

Inside Nemo the panel is a column of every window (nemo/sk_files_nemo.py). Only one window runs:
a second call shows the folder in the open one."""

import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from sk_files import APP_ID  # noqa: E402
from sk_files.config import setup_logging  # noqa: E402
from sk_files.panel import Panel  # noqa: E402


def folder_of(arg: str) -> Path:
    if arg.startswith("file://"):
        arg = unquote(urlparse(arg).path)
    p = Path(arg).expanduser()
    return p if p.is_dir() else p.parent


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="org.skorpion.SkFiles", flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.win = None

    def _window(self, folder: Path):
        if self.win is None:
            self.win = Gtk.ApplicationWindow(application=self, title="SKAI · sk_files")
            self.panel = Panel(folder)
            self.win.add(self.panel)
            width = max(320, min(int(self.panel.settings.width), 900))
            self.win.set_default_size(width, 820)
            self.win.show_all()
            self.panel._refresh_lock()
        else:
            self.panel.follow_folder(folder)
        self.win.present()

    def do_activate(self):
        self._window(Path.cwd())

    def do_open(self, files, _n, _hint):
        path = files[0].get_path() if files else None
        self._window(folder_of(path) if path else Path.cwd())


def main() -> int:
    setup_logging()
    GLib.set_prgname(APP_ID)  # X11 class / Wayland app_id "skorpion-sk-files"
    return App().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
