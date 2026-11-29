# sk_files — SKAI for the file manager

A plugin of [Skorpion OS](https://github.com/Endrx2008/skorpion_os) for **Nemo**, the file manager: every
Nemo window gets a **SKAI** column on the right of the file view, and the column always works in the
folder the window shows. From there SKAI creates, edits, finds and tidies the files of that folder; you
can also edit files yourself and search without the AI. *Italiano: [README.it.md](README.it.md).*

Works on Debian and Arch, in every Skorpion session (Cinnamon, i3, Hyprland): it is part of Nemo, not a
separate window. Other file managers (pcmanfm, pcmanfm-qt, Thunar, Dolphin, Nautilus) cannot host a side
panel, which is why Skorpion uses Nemo for this.

## Install

In Skorpion OS it is already there. Elsewhere:

```sh
sh install-deps.sh     # Nemo + nemo-python, GTK 3, requests, PyQt6, pdftotext, pkexec (apt or pacman)
sh install.sh          # links the extension into Nemo, adds "SKAI Files" to the menu
nemo -q                # close Nemo; open it again and the column is there
```

`sh install.sh --remove` takes it away again. For every user: copy this folder to a root-owned place
(e.g. `/usr/lib/sk_files`) and run `sudo sh install.sh --system` from there.

Without Nemo the same panel opens in a window of its own: `python3 main.py FOLDER` (menu: **SKAI Files**).

## The panel

- **Chat** — ask SKAI in plain words: "make a shopping list in shopping.md", "summarise report.txt into
  summary.pdf", "where did I write about the budget?", "rename all photos to 2026-…".
- **Editor** — open, edit and save text files (Ctrl+S), make new ones, **Export PDF**. PDF and ODT files
  open as read-only text. What is open in the editor is shown to SKAI too.
- **Search** — by name or by words inside the files, in all subfolders, without the AI. Double click a
  result to open it.

SKAI can make `.txt`, `.md`, `.pdf`, `.odt`, `.html`, `.csv`, `.json` and any other text file. PDF, ODT
and HTML are made from Markdown by Qt: no extra program needed. Word/Excel files are not made.

## Flags

| Flag | Off (default) / On |
|---|---|
| **Subfolders** | SKAI sees and changes only the open folder / also everything below it |
| **Read contents** | (on by default) SKAI reads inside the files / only sees their names |
| **Hidden files** | names starting with `.` are invisible to SKAI / visible |
| **Delete** | SKAI cannot delete / may delete, always after a Yes/No window (No is the default) |
| **Web** | no internet / SKAI may search DuckDuckGo |

Replacing the content of a file that exists always asks first, with the old and new text.

## Protected folders

SKAI can neither see nor change, until you press **Unlock…** and give the root password:

- everything outside your home folder;
- the hidden folders and files directly in your home (`~/.ssh`, `~/.config`, `~/.local`, `~/.bashrc` …);
- folders with keys or passwords wherever they are (`.ssh`, `.gnupg`, `keyrings`, `.mozilla` …).

Links are followed first, so a link cannot lead around the rule. Unlocking starts one small helper as
root with `pkexec` (one password for the session); **Lock again** or closing the window ends it.
A polkit agent must run in your session (Cinnamon has one; on i3 or Hyprland start one).

## SKAI and the size of the model

sk_files talks to the local Ollama set in `~/.config/skorpion-suite/settings.json` (default
`http://localhost:11434`) and uses the installed chat model with the most parameters, like every SKAI app.
Models are managed with SKAI Manager (Alt + F9). How much it gives the model depends on its size:

| Model | Context | Folder list | Text of one file | Lookups before acting | Actions per answer |
|---|---|---|---|---|---|
| small (< 4B) | 4k | 40 names, 1 subfolder level | 1 500 characters | 1 | 2 |
| medium (4–10B) | 8k | 150 names, 2 levels | 6 000 characters | 2 | 5 |
| large (≥ 10B) | 16k | 400 names, 4 levels | 12 000 characters | 3 | 10 |

Small models get a short prompt with examples; medium and large ones get every action and may first
read, search or list, then act. SKAI answers with JSON actions that sk_files checks and runs itself;
the chat then shows what was really done and what did not happen.

When SKAI_ Memory is installed (it comes with the `sk-notes` package) sk_files reads what the other SKAI
apps know and records each exchange in its own notes (`plugins/sk_files`).

Settings (the flags, the width of the column) are in `~/.config/sk_files/settings.json`, the log in
`~/.cache/sk_files/sk_files.log`.

## Themes

The panel uses the Skorpion colours, dark or light like the launcher and SKAI Manager
(`~/.config/pylauncher_settings/theme_config.json`), and switches at once when that theme changes.
Only the panel is styled: the rest of Nemo keeps its own theme.

## Files

| File | What it is |
|---|---|
| `nemo/sk_files_nemo.py` | the Nemo extension: places the column, tells it the folder |
| `sk_files/panel.py` | the panel (GTK 3): Chat, Editor, Search, flags, lock |
| `main.py` | the same panel in a window of its own (without Nemo) |
| `sk_files/agent.py` | one SKAI turn: JSON actions, checks, lookup rounds |
| `sk_files/prompts.py` | what SKAI is told, by model size |
| `sk_files/budget.py` | the limits of each model size |
| `sk_files/fsops.py`, `render_helper.py` | files: rules, reading, writing, search; PDF/ODT/HTML made by Qt in its own process |
| `sk_files/guard.py`, `root_helper.py` | protected folders and the root helper |
| `sk_files/ollama.py`, `web.py`, `config.py`, `theme.py` | Ollama, DuckDuckGo, settings, colours |
| `integration/`, `install.sh`, `install-deps.sh` | menu entry, installation, packages |

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). © 2026 Enrico Miot (EndrX), founder and maintainer of Skorpion OS.
