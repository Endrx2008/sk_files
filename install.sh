#!/bin/sh
# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Adds "SKAI here" to the right-click menu of pcmanfm and pcmanfm-qt (both read the standard
# file-manager actions folder), "SKAI Files" to the applications menu, and starts the sidebar daemon
# at login (it shows the sidebar next to every pcmanfm window), all pointing to this folder.
#   sh install.sh            for you only (~/.local/share)
#   sudo sh install.sh --system   for every user (/usr/share; keep this folder root-owned, e.g. /usr/lib/sk_files)
#   sh install.sh --remove   (add --system to remove the system-wide copy)
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
MAIN="$HERE/main.py"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
AUTOSTART="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
REMOVE=0
for a in "$@"; do
    case "$a" in
        --system) DATA=/usr/share; AUTOSTART=/etc/xdg/autostart ;;
        --remove) REMOVE=1 ;;
        *) echo "unknown option: $a"; exit 2 ;;
    esac
done
ACTIONS="$DATA/file-manager/actions"
APPS="$DATA/applications"
if [ "$REMOVE" = 1 ]; then
    rm -f "$ACTIONS/skai-here.desktop" "$APPS/sk-files.desktop" "$AUTOSTART/sk-files-daemon.desktop"
    echo "Removed from $DATA."
    exit 0
fi
mkdir -p "$ACTIONS" "$APPS" "$AUTOSTART"
sed "s|@MAIN@|$MAIN|g" "$HERE/integration/skai-here.desktop.in" > "$ACTIONS/skai-here.desktop"
sed "s|@MAIN@|$MAIN|g" "$HERE/integration/sk-files.desktop.in" > "$APPS/sk-files.desktop"
sed "s|@MAIN@|$MAIN|g" "$HERE/integration/sk-files-daemon.desktop.in" > "$AUTOSTART/sk-files-daemon.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" 2>/dev/null || true
echo "Installed: $ACTIONS/skai-here.desktop, $APPS/sk-files.desktop, $AUTOSTART/sk-files-daemon.desktop"
echo "Cinnamon, LXQt, LXDE start the sidebar at the next login. i3 and Hyprland do not read autostart:"
echo "  i3 (~/.config/i3/config):  exec --no-startup-id python3 \"$MAIN\" --daemon"
echo "  Hyprland:                  exec-once = python3 \"$MAIN\" --daemon"
echo "To start it now: python3 \"$MAIN\" --daemon &"
