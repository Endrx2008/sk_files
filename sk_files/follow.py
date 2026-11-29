# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Follows the folder open in pcmanfm / pcmanfm-qt: runs follow_worker.py (AT-SPI, the location bar
of the file manager window) in its own process and emits each new folder. Works on X11 and Wayland.
Needs python3-gi + gir1.2-atspi-2.0 (Debian) / python-gobject + at-spi2-core (Arch); without them
the sidebar only changes folder with "SKAI here" or the Folder… button."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from PyQt6.QtCore import QObject, QProcess, QTimer, pyqtSignal

log = logging.getLogger(__name__)
WORKER = Path(__file__).resolve().with_name("follow_worker.py")


def enable_qt_accessibility() -> None:
    """Qt apps (pcmanfm-qt) only talk to AT-SPI when the a11y bus says so: switch it on."""
    try:
        from PyQt6.QtCore import QVariant
        from PyQt6.QtDBus import QDBusConnection, QDBusInterface, QDBusVariant
        iface = QDBusInterface("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties",
                               QDBusConnection.sessionBus())
        iface.call("Set", "org.a11y.Status", "IsEnabled", QDBusVariant(QVariant(True)))
    except Exception as e:  # noqa: BLE001 - optional
        log.info("a11y bus not switched on: %s", e)


class FolderFollower(QObject):
    folder = pyqtSignal(str)
    unavailable = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc = QProcess(self)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._ended)
        self._buf = b""
        self._stopping = False
        self._gave_up = False

    def start(self):
        self.proc.start(sys.executable, ["-I", str(WORKER)])

    def stop(self):
        self._stopping = True
        self.proc.kill()

    def _ended(self, code, _status):
        """The worker stopped (e.g. the accessibility bus is gone): try again in 10 s."""
        if self._stopping or self._gave_up:
            return
        err = bytes(self.proc.readAllStandardError()).decode("utf-8", "replace").strip().splitlines()
        log.warning("folder follower stopped (%s): %s; retrying in 10 s", code, err[-1] if err else "")
        QTimer.singleShot(10000, lambda: None if self._stopping else self.start())

    def wait(self, ms: int = 2000):
        self.proc.waitForFinished(ms)

    def _read(self):
        self._buf += bytes(self.proc.readAllStandardOutput())
        *lines, self._buf = self._buf.split(b"\n")
        for raw in lines:
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("UNAVAILABLE"):
                self._gave_up = True  # missing library: retrying will not help
                self.unavailable.emit(line[12:])
            elif line.startswith("/"):
                self.folder.emit(line)
