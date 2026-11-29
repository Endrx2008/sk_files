#!/usr/bin/env python3
# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""sk_files: the SKAI sidebar for the file manager.

    python3 main.py [FOLDER or FILE]

The file manager's right-click action "SKAI here" runs this with the folder (or a file: its folder
is used). Only one sidebar runs: a second call hands its folder to the open one and quits."""

import os
import sys
from pathlib import Path

from PyQt6.QtCore import QByteArray
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

from sk_files import APP_ID, APP_NAME
from sk_files.config import setup_logging
from sk_files.sidebar import Sidebar

SERVER = f"{APP_ID}-{os.getuid()}"


def target_folder(argv) -> Path:
    if len(argv) > 1 and argv[1].strip():
        arg = argv[1]
        if arg.startswith("file://"):
            from urllib.parse import unquote, urlparse
            arg = unquote(urlparse(arg).path)
        p = Path(arg).expanduser()
        return p if p.is_dir() else p.parent
    return Path.cwd()


def hand_over(folder: Path) -> bool:
    """True when a sidebar is already open and took the folder."""
    sock = QLocalSocket()
    sock.connectToServer(SERVER)
    if not sock.waitForConnected(300):
        return False
    sock.write(QByteArray(str(folder).encode("utf-8")))
    sock.flush()
    sock.waitForBytesWritten(1000)
    sock.disconnectFromServer()
    return True


def main() -> int:
    setup_logging()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("Skorpion OS")
    app.setDesktopFileName(APP_ID)  # Wayland app_id, for the compositor's window rules
    folder = target_folder(sys.argv)
    if hand_over(folder):
        return 0

    win = Sidebar(folder)
    server = QLocalServer()
    QLocalServer.removeServer(SERVER)  # a stale socket left by a crash

    def receive():
        conn = server.nextPendingConnection()
        if conn is None:
            return

        def read():
            data = bytes(conn.readAll()).decode("utf-8", "replace").strip()
            if data:
                win.set_folder(Path(data))
                win.showNormal()
                win.raise_()
                win.activateWindow()

        conn.readyRead.connect(read)
        conn.disconnected.connect(conn.deleteLater)

    server.newConnection.connect(receive)
    server.listen(SERVER)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
