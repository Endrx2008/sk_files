# sk_files: SKAI for the file manager

A plugin of [Skorpion OS](https://github.com/Endrx2008/skorpion_os) for **Nemo**, the file manager: every
Nemo window gets a **SKAI** column on the right of the file view: one chat that always works in the
folder the window shows. Ask in plain words and SKAI tidies, creates, finds or deletes files there, one
or hundreds at a time. *Italiano: [README.it.md](README.it.md).*

Works on Debian and Arch, in every Skorpion session (Cinnamon, i3, Hyprland): it is part of Nemo, not a
separate window. Other file managers (pcmanfm, pcmanfm-qt, Thunar, Dolphin, Nautilus) cannot host a side
panel, which is why Skorpion uses Nemo for this.

## Versions in Skorpion OS

Skorpion OS includes sk_files, but each ISO carries the version that was ready when the ISO was built,
so the one in this repository may be newer. The updates reach Skorpion OS with its next version; you
can also install the latest release yourself at any time, as described below.

## Install

```sh
sh install-deps.sh     # Nemo + nemo-python, GTK 3, requests, PyQt6, pdftotext, pkexec (apt or pacman)
sh install.sh          # links the extension into Nemo, adds "SKAI Files" to the menu
nemo -q                # close Nemo; open it again and the column is there
```

`sh install.sh --remove` takes it away again. For every user: copy this folder to a root-owned place
(e.g. `/usr/lib/sk_files`) and run `sudo sh install.sh --system` from there.

Without Nemo the same panel opens in a window of its own: `python3 main.py FOLDER` (menu: **SKAI Files**).

## The panel

It looks like the rest of Nemo (system theme, light or dark); only the name SKAI is Skorpion orange.

- **Header**: the folder Nemo shows. When you open another folder in Nemo the panel follows it; the
  change shows here only, never in the chat.
- **Chat**: write in the box (Enter makes a new line, **Ctrl+Enter** sends, like the other SKAI
  plugins): "put the photos in a folder", "make a shopping list in shopping.md", "summarise
  report.txt into summary.pdf", "where did I write about the budget?", "delete the .tmp files".
  After every answer a dimmed line says what really happened ("Done", "Did not happen", or
  "No files were changed").
- **Settings** (menu button in the header): what SKAI may do, the model in use, New conversation.

Several steps go in one answer and run in order, each using what the earlier ones made: "create
notes.md, put it in docs/ and rename old.txt" is done in one go (up to 3 actions with a small model,
5 medium, 10 large).

SKAI can work on single files or on groups: "every `*.jpg` into `photos/`" is one action, so even a small
model can tidy hundreds of files. Moving more than 10 files at once shows the whole list and asks first;
deleting always asks (one file or a group); replacing the content of a file shows the old and new text and
asks. **No** is always the default.

SKAI may ask to open a subfolder to work better inside it: a **Go to …** button appears in the chat, and
Nemo opens it only when you press it; then SKAI goes on with the task there. It cannot go back up or out:
that is up to you.

SKAI can make `.txt`, `.md`, `.pdf`, `.odt`, `.html`, `.csv`, `.json` and any other text file. PDF, ODT
and HTML are made from Markdown by Qt in a separate process. Word/Excel files are not made.

## What SKAI may do

| Setting | Off (default) / On |
|---|---|
| **Work in the subfolders too** | only the open folder / also everything below it |
| **Read what is inside the files** | (on by default) SKAI reads inside the files / only sees their names |
| **See hidden files** | names starting with `.` are invisible to SKAI / visible |
| **Delete files** | SKAI cannot delete / may delete, always after a Yes/No window |
| **Search the web** | no internet / SKAI may search DuckDuckGo |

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
`http://localhost:11434`). The model is chosen only in SKAI Manager (Alt + F9), there is no model selector in
sk_files: the chosen chat model is used if it is installed; on automatic (or if the chosen model was removed)
it is the installed chat model with the most parameters, and embedding models are never used. If AI is turned
off for sk_files in SKAI Manager, SKAI shows "AI unavailable". The choice is read again at every request.
sk_files lists itself in SKAI Manager when Nemo loads it. How much it gives the model depends on its size:

| Model | Context | Folder list | Text of one file | Lookups before acting | Actions per answer |
|---|---|---|---|---|---|
| small (< 4B) | 4k | 40 names, 1 subfolder level | 1 500 characters | 1 | 3 |
| medium (4-10B) | 8k | 150 names, 2 levels | 6 000 characters | 2 | 5 |
| large (≥ 10B) | 16k | 400 names, 4 levels | 12 000 characters | 3 | 10 |

Small models get a short prompt with examples; medium and large ones get every action and may first
read, search or list, then act. SKAI answers with JSON actions that sk_files checks and runs itself;
the chat then shows what was really done and what did not happen.

When SKAI_ Memory is installed (it comes with the `sk-notes` package) sk_files reads what the other SKAI
apps know and records each exchange in its own notes (`plugins/sk_files`).

Settings (what SKAI may do, the width of the column) are in `~/.config/sk_files/settings.json`, the log in
`~/.cache/sk_files/sk_files.log`.

## Themes

The panel uses the system GTK theme, like Nemo: if you switch Nemo (or the desktop) to dark or light, the
panel follows. Only the name SKAI keeps the Skorpion orange.

## Files

| File | What it is |
|---|---|
| `nemo/sk_files_nemo.py` | the Nemo extension: places the column, tells it the folder, opens a subfolder on Go to |
| `sk_files/panel.py` | the panel (GTK 3): header, chat, settings, lock, approvals |
| `main.py` | the same panel in a window of its own (without Nemo) |
| `sk_files/agent.py` | one SKAI turn: JSON actions, checks, lookup rounds |
| `sk_files/prompts.py` | what SKAI is told, by model size |
| `sk_files/budget.py` | the limits of each model size |
| `sk_files/fsops.py`, `render_helper.py` | files: rules, groups (`*.jpg`), reading, writing, search; PDF/ODT/HTML made by Qt in its own process |
| `sk_files/guard.py`, `root_helper.py` | protected folders and the root helper |
| `sk_files/ollama.py`, `web.py`, `config.py`, `theme.py` | Ollama, DuckDuckGo, settings, colours |
| `integration/`, `install.sh`, `install-deps.sh` | menu entry, installation, packages |

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). © 2026 Enrico Miot (EndrX), founder and maintainer of Skorpion OS.
