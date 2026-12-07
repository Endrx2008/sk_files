# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""sk_files inside Nemo: the SKAI column on the right of every Nemo window.

Nemo loads this file from ~/.local/share/nemo-python/extensions/ (or /usr/share/nemo-python/extensions/),
where install.sh puts a link to it; the link leads back to this repository, where the rest of sk_files
lives. Nemo calls get_widget() each time a window shows another folder: the first call builds the
panel and places it in a column on the right of the file view; later calls only tell it the folder.
If the column cannot be placed (a future Nemo with another layout), the panel goes above the file
list instead, which is the place Nemo itself offers to extensions."""

import logging
import os
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(os.path.realpath(__file__)).parent.parent))

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Nemo", "3.0")
from gi.repository import GLib, GObject, Gtk, Nemo  # noqa: E402

from sk_files.config import Settings, register_skai, setup_logging  # noqa: E402
from sk_files.panel import Panel  # noqa: E402

log = logging.getLogger("sk_files.nemo")


def _local_path(uri: str):
    if not uri.startswith("file://"):
        return None  # trash://, network://, ...: the panel keeps the last real folder
    return Path(unquote(urlparse(uri).path))


def _navigate(window, path: Path) -> None:
    """Make this Nemo window show a folder: type it into Nemo's own location entry and activate it."""
    def walk(w):
        if "LocationEntry" in GObject.type_name(w.__gtype__):
            return w
        if isinstance(w, Gtk.Container):
            for c in w.get_children():
                found = walk(c)
                if found:
                    return found
        return None
    entry = walk(window)
    if entry is None:
        log.warning("Nemo location entry not found: cannot open %s", path)
        return
    entry.set_text(str(path))
    entry.emit("activate")


def _views_paned(window):
    """Nemo's Gtk.Paned with the side pane on the left and the file views on the right."""
    def walk(w):
        if isinstance(w, Gtk.Paned):
            return w
        if isinstance(w, Gtk.Container):
            for c in w.get_children():
                found = walk(c)
                if found:
                    return found
        return None
    return walk(window)


class SkFilesColumn(GObject.GObject, Nemo.LocationWidgetProvider):
    def __init__(self):
        super().__init__()
        setup_logging()
        register_skai()  # lists sk_files in SKAI Manager; never raises

    def get_widget(self, uri, window):
        if "Desktop" in type(window).__name__ or "Desktop" in GObject.type_name(window.__gtype__):
            return None  # the desktop of nemo-desktop: no panel there
        path = _local_path(uri)
        panel = getattr(window, "_skai_panel", None)
        if panel is None:
            panel = Panel(path or Path.home(), navigate=lambda p, w=window: _navigate(w, p))
            window._skai_panel = panel
            window._skai_mode = "pending"
            GLib.idle_add(self._dock_right, window, panel)
        elif path is not None:
            panel.follow_folder(path)
        if getattr(window, "_skai_mode", "") == "top":
            # above the file list: Nemo drops the old location widgets at every folder change
            if panel.get_parent() is not None:
                panel.get_parent().remove(panel)
            holder = Gtk.Box()
            holder.pack_start(panel, True, True, 0)
            holder.set_size_request(-1, 420)
            holder.show_all()
            return holder
        return None

    @staticmethod
    def _dock_right(window, panel):
        outer = _views_paned(window)
        if outer is None or outer.get_child2() is None:
            log.warning("Nemo layout not recognised: the SKAI panel goes above the file list")
            window._skai_mode = "top"
            return False
        views = outer.get_child2()
        outer.remove(views)
        inner = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        inner.pack1(views, True, False)
        inner.pack2(panel, False, False)
        outer.pack2(inner, True, False)
        inner.show_all()
        width = max(320, min(int(panel.settings.width), 900))

        def place():
            total = inner.get_allocated_width()
            if total > 1:
                inner.set_position(max(250, total - width))
            return False
        GLib.idle_add(place)

        def remember(*_):
            w = panel.get_allocated_width()
            if w > 100:
                panel.settings.width = w
                try:
                    panel.settings.save()
                except OSError:
                    pass
        window.connect("delete-event", lambda *a: remember() or False)
        window._skai_mode = "right"
        log.info("SKAI column placed on the right")
        return False
