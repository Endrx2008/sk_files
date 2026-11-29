# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reads the folder open in pcmanfm / pcmanfm-qt from the accessibility bus (AT-SPI) and prints it
on stdout, one line each time it changes. Runs as its own process (started by follow.py): the AT-SPI
library and Qt's own accessibility do not work together inside one process. No Qt here.

    python3 -I follow_worker.py
Prints "UNAVAILABLE <why>" and exits when AT-SPI for Python is missing."""

import os
import sys
import time
import warnings
from urllib.parse import unquote, urlparse

APPS = ("pcmanfm", "pcmanfm-qt")
POLL = 0.7


def path_from_text(text):
    text = (text or "").strip()
    if text.startswith("file://"):
        text = unquote(urlparse(text).path)
    if text.startswith("~"):
        text = os.path.expanduser(text)
    return text if text.startswith("/") and os.path.isdir(text) else ""


class Follower:
    def __init__(self, Atspi):
        self.A = Atspi
        self.entry = None
        self.entry_frame = None

    def frames(self):
        A = self.A
        desk = A.get_desktop(0)
        try:
            desk.clear_cache()  # a file manager started after us must show up
        except Exception:
            pass
        out = []
        for i in range(desk.get_child_count()):
            app = desk.get_child_at_index(i)
            if app is None or (app.get_name() or "") not in APPS:
                continue
            for j in range(app.get_child_count()):
                fr = app.get_child_at_index(j)
                if fr is not None and fr.get_role() == A.Role.FRAME:
                    out.append(fr)
        return out

    def current(self):
        A = self.A
        frames = self.frames()
        if not frames:
            self.entry = None
            return ""
        active = [f for f in frames if f.get_state_set().contains(A.StateType.ACTIVE)]
        if active:
            frame = active[0]
        elif self.entry_frame in frames:  # SKAI or another app is in front: the last window used
            frame = self.entry_frame
        else:
            frame = frames[-1]
        if self.entry is not None and self.entry_frame == frame:
            p = path_from_text(A.Text.get_text(self.entry, 0, -1))
            if p:
                return p
        self.entry, self.entry_frame = self.find_entry(frame), frame
        if self.entry is None:
            return ""
        return path_from_text(A.Text.get_text(self.entry, 0, -1))

    def find_entry(self, frame):
        """The text field whose text is an existing folder (the location bar), breadth first."""
        A = self.A
        skip = (A.Role.MENU_BAR, A.Role.MENU, A.Role.LIST, A.Role.TABLE, A.Role.TREE_TABLE, A.Role.LAYERED_PANE)
        queue, seen = [frame], 0
        while queue and seen < 600:
            node = queue.pop(0)
            seen += 1
            try:
                role = node.get_role()
                if role in (A.Role.TEXT, A.Role.ENTRY) and node.get_text_iface() is not None:
                    if path_from_text(A.Text.get_text(node, 0, -1)):
                        return node
                if role in skip:  # menus and the file view: big and never the location bar
                    continue
                for k in range(node.get_child_count()):
                    c = node.get_child_at_index(k)
                    if c is not None:
                        queue.append(c)
            except Exception:
                continue
        return None


def main():
    warnings.simplefilter("ignore")
    try:
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi
    except (ImportError, ValueError) as e:
        print(f"UNAVAILABLE AT-SPI for Python is missing ({e})", flush=True)
        return
    f = Follower(Atspi)
    last = candidate = ""
    while True:
        try:
            path = f.current()
        except Exception:  # an app quit while we looked: try again
            f.entry = None
            path = ""
        # only a folder that stays for two looks: not every step while someone types a path
        if path and path != last and path == candidate:
            last = path
            print(path, flush=True)
        candidate = path
        time.sleep(POLL)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, BrokenPipeError):
        sys.exit(0)
