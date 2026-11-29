#!/usr/bin/env python3
# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""sk_files: the SKAI sidebar for the file manager.

    python3 main.py [FOLDER or FILE]     open the sidebar (next to pcmanfm when one is open)
    python3 main.py --daemon             started at login: hidden, it appears with every pcmanfm
                                         window, glued to its right side, and follows its folder

The file manager's right-click action "SKAI here" runs this with the folder (or a file: its folder
is used). Only one sidebar runs: a second call hands its folder to the open one and quits."""

import os
import sys
from pathlib import Path

from PyQt6.QtCore import QByteArray
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import QApplication

from sk_files import APP_ID
from sk_files.config import setup_logging
from sk_files.sidebar import Sidebar

SERVER = f"{APP_ID}-{os.getuid()}"


def target_folder(argv) -> Path | None:
    args = [a for a in argv[1:] if a != "--daemon" and a.strip()]
    if args:
        arg = args[0]
        if arg.startswith("file://"):
            from urllib.parse import unquote, urlparse
            arg = unquote(urlparse(arg).path)
        p = Path(arg).expanduser()
        return p if p.is_dir() else p.parent
    return None


def hand_over(folder: Path | None, send: bool = True) -> bool:
    """True when a sidebar is already open (and, with send, took the folder)."""
    sock = QLocalSocket()
    sock.connectToServer(SERVER)
    if not sock.waitForConnected(300):
        return False
    if not send:
        sock.disconnectFromServer()
        return True
    sock.write(QByteArray((str(folder) if folder else "-").encode("utf-8")))
    sock.flush()
    sock.waitForBytesWritten(1000)
    sock.disconnectFromServer()
    return True


def main() -> int:
    setup_logging()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_ID)  # X11 WM_CLASS "skorpion-sk-files", like the other Skorpion windows
    app.setOrganizationName("Skorpion OS")
    app.setDesktopFileName(APP_ID)  # Wayland app_id, for the compositor's window rules
    daemon = "--daemon" in sys.argv
    folder = target_folder(sys.argv)
    if hand_over(folder, send=not daemon):
        return 0
    app.setQuitOnLastWindowClosed(not daemon)

    win = Sidebar(folder or Path.home(), daemon=daemon)
    server = QLocalServer()
    QLocalServer.removeServer(SERVER)  # a stale socket left by a crash

    def receive():
        conn = server.nextPendingConnection()
        if conn is None:
            return

        def read():
            data = bytes(conn.readAll()).decode("utf-8", "replace").strip()
            if data:
                win.bring_up(None if data == "-" else Path(data))

        conn.readyRead.connect(read)
        conn.disconnected.connect(conn.deleteLater)

    server.newConnection.connect(receive)
    server.listen(SERVER)
    win.start_attached()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
