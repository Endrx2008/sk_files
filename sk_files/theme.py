# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The panel uses the system GTK theme, like the rest of Nemo (light or dark, fonts, buttons). Only the
Skorpion orange marks SKAI: the name in the header and in the chat."""

ACCENT = "#e05c00"  # Skorpion orange, readable on light and dark themes


def css() -> str:
    return ".skai-panel { padding: 0; }\n"
