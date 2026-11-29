#!/bin/sh
# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
#
# System packages for sk_files (Nemo + its Python extensions, GTK 3, requests; PyQt6 only makes PDF/ODT
# in a separate process; pdftotext reads PDFs; pkexec unlocks protected folders). apt or pacman.
set -e
if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get install -y nemo nemo-python python3-gi gir1.2-gtk-3.0 python3-requests python3-pyqt6 poppler-utils
    # pkexec has its own package from Debian 13; older releases ship it in policykit-1
    sudo apt-get install -y pkexec || sudo apt-get install -y policykit-1
elif command -v pacman >/dev/null 2>&1; then
    sudo pacman -S --needed --noconfirm nemo nemo-python python-gobject gtk3 python-requests python-pyqt6 poppler polkit
else
    echo "Neither apt nor pacman found: install Nemo with nemo-python, PyGObject + GTK 3, requests, PyQt6,"
    echo "pdftotext (poppler) and pkexec (polkit)."
    exit 1
fi
echo "Done. A polkit agent must run in your session for the Unlock button (Cinnamon has one;"
echo "on i3 or Hyprland start e.g. lxqt-policykit-agent or polkit-gnome-authentication-agent-1)."
