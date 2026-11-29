# sk_files — SKAI for the file manager

A sidebar of [Skorpion OS](https://github.com/Endrx2008/skorpion_os) for the file manager: right-click a
folder → **SKAI here**, and a narrow window opens on the right edge of the screen. From there **SKAI**
creates, edits, finds and tidies the files of that folder; you can also edit files yourself and search
without the AI. *Italiano: [README.it.md](README.it.md).*

Works with **pcmanfm** and **pcmanfm-qt** (both read the standard file-manager actions), on Debian and Arch.

## Install

In Skorpion OS it is already there. Elsewhere:

```sh
sh install-deps.sh     # PyQt6, requests, pdftotext, pkexec (apt or pacman)
sh install.sh          # adds "SKAI here" to the right-click menu and "SKAI Files" to the menu
```

Then close and reopen the file manager. `sh install.sh --remove` takes both entries away again.
For every user: copy this folder to a root-owned place (e.g. `/usr/lib/sk_files`) and run
`sudo sh install.sh --system` from there.

You can also start it by hand: `python3 main.py FOLDER`. Only one sidebar runs: a second "SKAI here"
moves the open sidebar to the new folder.

## The sidebar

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
root with `pkexec` (one password for the session); **Lock again** or closing the sidebar ends it.
A polkit agent must run in your session (LXQt and LXDE have one; on i3 or Hyprland start one).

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

Settings (the flags, the width) are in `~/.config/sk_files/settings.json`, the log in
`~/.cache/sk_files/sk_files.log`.

## Files

| File | What it is |
|---|---|
| `main.py` | start, one sidebar only |
| `sk_files/sidebar.py` | the window: Chat, Editor, Search, flags, lock |
| `sk_files/agent.py` | one SKAI turn: JSON actions, checks, lookup rounds |
| `sk_files/prompts.py` | what SKAI is told, by model size |
| `sk_files/budget.py` | the limits of each model size |
| `sk_files/fsops.py` | files: rules, reading, writing (PDF/ODT/HTML), search |
| `sk_files/guard.py`, `root_helper.py` | protected folders and the root helper |
| `sk_files/ollama.py`, `web.py`, `config.py`, `theme.py` | Ollama, DuckDuckGo, settings, colours |
| `integration/`, `install.sh`, `install-deps.sh` | right-click action, menu entry, packages |

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). © 2026 Enrico Miot (EndrX), founder and maintainer of Skorpion OS.
