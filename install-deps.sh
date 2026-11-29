#!/bin/sh
# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
#
# System packages for sk_files (already in Skorpion OS). Debian/Ubuntu (apt) or Arch (pacman).
set -e
if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get install -y python3-pyqt6 python3-requests poppler-utils \
        python3-gi gir1.2-atspi-2.0 at-spi2-core xdotool wmctrl x11-utils
    # pkexec has its own package from Debian 13; older releases ship it in policykit-1
    sudo apt-get install -y pkexec || sudo apt-get install -y policykit-1
elif command -v pacman >/dev/null 2>&1; then
    sudo pacman -S --needed --noconfirm python-pyqt6 python-requests poppler polkit \
        python-gobject at-spi2-core xdotool wmctrl xorg-xprop xorg-xwininfo
else
    echo "Neither apt nor pacman found: install PyQt6, requests, pdftotext (poppler), pkexec (polkit),"
    echo "PyGObject + AT-SPI, xdotool, wmctrl, xprop, xwininfo."
    exit 1
fi
echo "Done. A polkit agent must run in your session for the Unlock button (LXQt/LXDE have one;"
echo "on i3 or Hyprland start e.g. lxqt-policykit-agent or polkit-gnome-authentication-agent-1)."
