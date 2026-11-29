# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Skorpion colours (same as the launcher and SKAI Manager), dark by default, as GTK CSS.
Every rule is scoped to the .skai panel: the rest of Nemo keeps its own theme. The theme follows
~/.config/pylauncher_settings/theme_config.json, also while the panel is open."""

FONT = "'JetBrains Mono', 'JetBrainsMono Nerd Font', 'Fira Code', monospace"

PALETTES = {
    "dark": {"bg": "#0d0d0d", "bg2": "#141414", "bg3": "#1c1c1c", "hover": "#222222", "accent": "#e05c00",
             "accent2": "#ff7a1a", "on_accent": "#000000", "text": "#e8e8e8", "muted": "#9a9a9a",
             "border": "#2a2a2a", "red": "#ff4444", "green": "#39d353", "select": "rgba(224, 92, 0, 0.35)"},
    "light": {"bg": "#f6f4f1", "bg2": "#ffffff", "bg3": "#efebe6", "hover": "#e8e3dc", "accent": "#c75200",
              "accent2": "#e05c00", "on_accent": "#ffffff", "text": "#1a1a1a", "muted": "#5e5a55",
              "border": "#d9d3cb", "red": "#cf222e", "green": "#1a7f37", "select": "rgba(199, 82, 0, 0.25)"},
}


def colours(theme: str) -> dict:
    return PALETTES.get(theme, PALETTES["dark"])


def css(theme: str) -> str:
    c = colours(theme)
    return f"""
.skai {{ background-color: {c['bg']}; color: {c['text']}; font-family: {FONT}; font-size: 10pt; padding: 8px; }}
.skai label {{ color: {c['text']}; }}
.skai .skai-title {{ color: {c['accent']}; font-weight: bold; font-size: 12pt; }}
.skai .skai-muted {{ color: {c['muted']}; font-size: 9pt; }}
.skai textview, .skai textview text, .skai entry, .skai list, .skai list row {{
    background-color: {c['bg2']}; color: {c['text']}; }}
.skai textview text selection, .skai entry selection {{ background-color: {c['select']}; color: {c['text']}; }}
.skai list row:selected, .skai list row:hover {{ background-color: {c['select']}; }}
.skai entry, .skai scrolledwindow.skai-box {{ border: 1px solid {c['border']}; border-radius: 0; box-shadow: none; }}
.skai entry:focus, .skai scrolledwindow.skai-box:focus-within {{ border-color: {c['accent']}; }}
.skai button {{ background-image: none; background-color: {c['bg3']}; color: {c['text']};
    border: 1px solid {c['border']}; border-radius: 0; box-shadow: none; text-shadow: none; padding: 3px 10px; }}
.skai button label {{ color: {c['text']}; }}
.skai button:hover {{ background-color: {c['hover']}; border-color: {c['accent']}; }}
.skai button:disabled, .skai button:disabled label {{ color: {c['muted']}; }}
.skai button.skai-primary {{ background-color: {c['accent']}; border-color: {c['accent']}; }}
.skai button.skai-primary label {{ color: {c['on_accent']}; }}
.skai button.skai-primary:hover {{ background-color: {c['accent2']}; }}
.skai checkbutton label {{ color: {c['text']}; }}
.skai checkbutton check {{ background-image: none; background-color: {c['bg2']}; border: 1px solid {c['muted']};
    border-radius: 0; min-width: 12px; min-height: 12px; -gtk-icon-source: none; }}
.skai checkbutton check:checked {{ background-color: {c['accent']}; border-color: {c['accent']}; }}
.skai notebook, .skai notebook stack {{ background-color: {c['bg2']}; }}
.skai notebook header {{ background-color: {c['bg']}; border: none; box-shadow: none; }}
.skai notebook header tab {{ background-color: {c['bg3']}; border: 1px solid {c['border']}; padding: 4px 12px;
    border-radius: 0; box-shadow: none; }}
.skai notebook header tab label {{ color: {c['text']}; }}
.skai notebook header tab:checked {{ background-color: {c['accent']}; }}
.skai notebook header tab:checked label {{ color: {c['on_accent']}; }}
.skai .skai-locked {{ background-color: {c['red']}; padding: 4px 6px; }}
.skai .skai-locked label {{ color: #ffffff; font-weight: bold; }}
.skai .skai-rooted {{ background-color: {c['accent']}; padding: 4px 6px; }}
.skai .skai-rooted label {{ color: {c['on_accent']}; font-weight: bold; }}
.skai .skai-locked button label, .skai .skai-rooted button label {{ color: {c['text']}; font-weight: normal; }}
.skai.dialog, .skai.message-dialog, .skai .dialog-action-area {{ background-color: {c['bg']}; }}
.skai.message-dialog .titlebar, .skai.message-dialog headerbar {{ background-color: {c['bg']}; }}
.skai .skai-editor text {{ font-family: {FONT}; }}
"""
