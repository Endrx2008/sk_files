# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Skorpion colours (same as the launcher and SKAI Manager), dark by default, and the stylesheet."""

FONT = "'JetBrains Mono', 'JetBrainsMono Nerd Font', 'Fira Code', monospace"

PALETTES = {
    "dark": {"bg": "#0d0d0d", "bg2": "#141414", "bg3": "#1c1c1c", "hover": "#222222", "accent": "#e05c00",
             "on_accent": "#000000", "text": "#e8e8e8", "muted": "#9a9a9a", "border": "#2a2a2a",
             "red": "#ff4444", "green": "#39d353"},
    "light": {"bg": "#f6f4f1", "bg2": "#ffffff", "bg3": "#efebe6", "hover": "#e8e3dc", "accent": "#c75200",
              "on_accent": "#ffffff", "text": "#1a1a1a", "muted": "#5e5a55", "border": "#d9d3cb",
              "red": "#cf222e", "green": "#1a7f37"},
}


def stylesheet(theme: str) -> str:
    c = PALETTES.get(theme, PALETTES["dark"])
    return f"""
* {{ font-family: {FONT}; font-size: 10pt; color: {c['text']}; }}
QWidget {{ background: {c['bg']}; }}
QTabWidget::pane {{ border: 1px solid {c['border']}; background: {c['bg2']}; }}
QTabBar::tab {{ background: {c['bg3']}; padding: 5px 12px; border: 1px solid {c['border']}; }}
QTabBar::tab:selected {{ background: {c['accent']}; color: {c['on_accent']}; }}
QPlainTextEdit, QTextBrowser, QLineEdit, QListWidget {{
    background: {c['bg2']}; border: 1px solid {c['border']}; selection-background-color: {c['accent']}; }}
QPushButton {{ background: {c['bg3']}; border: 1px solid {c['border']}; padding: 4px 10px; }}
QPushButton:hover {{ background: {c['hover']}; border-color: {c['accent']}; }}
QPushButton#primary {{ background: {c['accent']}; color: {c['on_accent']}; border: none; }}
QPushButton:disabled {{ color: {c['muted']}; }}
QCheckBox::indicator:checked {{ background: {c['accent']}; border: 1px solid {c['accent']}; }}
QCheckBox::indicator {{ width: 12px; height: 12px; border: 1px solid {c['muted']}; }}
QLabel#title {{ color: {c['accent']}; font-weight: bold; font-size: 12pt; }}
QLabel#muted {{ color: {c['muted']}; font-size: 9pt; }}
QFrame#locked {{ background: {c['red']}; }}
QFrame#locked QLabel {{ background: {c['red']}; color: #ffffff; font-weight: bold; }}
QFrame#rooted {{ background: {c['accent']}; }}
QFrame#rooted QLabel {{ background: {c['accent']}; color: {c['on_accent']}; font-weight: bold; }}
"""


def colours(theme: str) -> dict:
    return PALETTES.get(theme, PALETTES["dark"])
