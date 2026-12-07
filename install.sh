#!/bin/sh
# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Puts the SKAI column into Nemo (a link to nemo/sk_files_nemo.py in Nemo's Python extensions folder)
# and "SKAI Files" (the panel in a window of its own) into the applications menu.
#   sh install.sh                  for you only (~/.local/share)
#   sudo sh install.sh --system    for every user (/usr/share; keep this folder root-owned, e.g. /usr/lib/sk_files)
#   sh install.sh --remove         (add --system to remove the system-wide copy)
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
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
EXT="$DATA/nemo-python/extensions"
APPS="$DATA/applications"
SKAI_APPS="$DATA/skorpion-suite/apps.d"   # descriptor that lists sk_files in SKAI Manager
# entries of the older pcmanfm version of sk_files, removed in both cases
rm -f "$DATA/file-manager/actions/skai-here.desktop" "$AUTOSTART/sk-files-daemon.desktop"
if [ "$REMOVE" = 1 ]; then
    rm -f "$EXT/sk_files_nemo.py" "$APPS/sk-files.desktop" "$SKAI_APPS/sk_files.json"
    echo "Removed from $DATA. Close Nemo (nemo -q) and open it again."
    exit 0
fi
mkdir -p "$EXT" "$APPS" "$SKAI_APPS"
cp "$HERE/integration/sk_files.json" "$SKAI_APPS/sk_files.json"
ln -sf "$HERE/nemo/sk_files_nemo.py" "$EXT/sk_files_nemo.py"
sed "s|@MAIN@|$HERE/main.py|g" "$HERE/integration/sk-files.desktop.in" > "$APPS/sk-files.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" 2>/dev/null || true
echo "Installed: $EXT/sk_files_nemo.py -> $HERE/nemo/sk_files_nemo.py"
echo "           $APPS/sk-files.desktop"
echo "           $SKAI_APPS/sk_files.json"
echo "Close Nemo (nemo -q) and open it again: every window gets the SKAI column on the right."
