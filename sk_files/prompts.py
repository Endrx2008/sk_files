# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""System prompts. Small models get a short prompt led by examples; medium and large ones get the
full list of actions, several actions per answer and lookup rounds."""

from __future__ import annotations

from .budget import Budget
from .config import Settings

LOOKUPS = ("read", "search", "list", "web")


def allowed_types(s: Settings) -> list[str]:
    types = ["create", "edit", "move", "move_many", "mkdir", "enter", "search", "list"]
    if s.read_contents:
        types.append("read")
    if s.allow_delete:
        types += ["delete", "delete_many"]
    if s.web_search:
        types.append("web")
    return types


def _action_lines(s: Settings, b: Budget) -> list[str]:
    rich = "for .pdf and .odt write the content in Markdown"
    lines = [
        '{"type":"create","path":"name.ext","content":"..."} = new file (.txt .md .pdf .odt .html .csv .json ...; '
        + rich + ")",
        '{"type":"edit","path":"name.ext","content":"the whole new text"} = replace a file\'s text',
    ]
    if b.tier != "small":
        lines.append('{"type":"edit","path":"name.ext","find":"old words","replace":"new words"} = change only a part')
    lines += [
        '{"type":"move","from":"old name","to":"new name"} = rename or move one file or folder',
        '{"type":"move_many","pattern":"*.jpg","to":"photos"} = move every file matching the pattern into a folder '
        '(made if missing); use it to tidy many files at once',
        '{"type":"mkdir","path":"folder name"} = new folder',
    ]
    if s.allow_delete:
        lines.append('{"type":"delete","path":"name"} = delete one file or folder (the user is asked first)')
        lines.append('{"type":"delete_many","pattern":"*.tmp"} = delete every file matching the pattern (the user is asked first)')
    if s.read_contents:
        lines.append('{"type":"read","path":"name"} = read a file before you summarise or change it')
    lines.append('{"type":"search","query":"words","contents":' + ("true" if s.read_contents else "false")
                 + '} = find files by name' + (" or by text inside" if s.read_contents else ""))
    if b.tier != "small" and s.subfolders:
        lines.append('{"type":"list","path":"subfolder"} = see a subfolder')
    if s.web_search:
        lines.append('{"type":"web","query":"words"} = search the internet')
    lines.append('{"type":"enter","path":"subfolder"} = ask the user to open a subfolder, to work inside it; '
                 'it cannot go back up (that is for the user)')
    return lines


def system_prompt(s: Settings, b: Budget) -> str:
    where = ("Paths are relative to the open folder; subfolders are allowed (\"sub/name.txt\")."
             if s.subfolders else
             "Use only plain names in the open folder: no \"/\", no subfolders.")
    head = [
        "You are SKAI, the file assistant of Skorpion OS, in a sidebar of the file manager.",
        "You work ONLY inside the open folder shown below. You cannot run programs.",
        'Answer ONLY with one JSON object with two keys: "reply" (one short sentence for the user) and '
        f'"actions" (a list of at most {b.max_actions} actions).',
        'When the user asks to make, change, move or find files, put the actions in the list: the reply alone '
        'does nothing. Use an empty list only when the user just chats.',
        "",
        "Actions:",
        *_action_lines(s, b),
        "",
        "Rules:",
        f"- {where}",
        "- Use the real names from the folder list (new files excepted). Never invent what a file contains.",
        "- The actions run in the order you write them: a later action may use what an earlier one made "
        "(create a file, then move it).",
        "- Write files completely and well formatted, in the language the user writes in.",
    ]
    if not s.read_contents:
        head.append("- You cannot read inside files: you only see their names.")
    if not s.allow_delete:
        head.append("- Deleting is turned off: if asked, say the user must turn on the Delete flag.")
    if b.tier == "small":
        head += [
            "",
            "Examples:",
            'User: make a shopping list in markdown',
            '{"reply":"I made shopping.md.","actions":[{"type":"create","path":"shopping.md",'
            '"content":"# Shopping\\n\\n- milk\\n- bread"}]}',
            "User: what is in notes.txt?",
            ('{"reply":"I am reading it.","actions":[{"type":"read","path":"notes.txt"}]}' if s.read_contents
             else '{"reply":"I can only see file names: turn on Read contents.","actions":[]}'),
            "User: make docs/todo.md with milk, and rename old.txt to new.txt",
            '{"reply":"Done.","actions":[{"type":"mkdir","path":"docs"},{"type":"create","path":"docs/todo.md",'
            '"content":"- milk"},{"type":"move","from":"old.txt","to":"new.txt"}]}' if s.subfolders else
            '{"reply":"Done.","actions":[{"type":"create","path":"todo.md","content":"- milk"},'
            '{"type":"move","from":"old.txt","to":"new.txt"}]}',
            "User: hello",
            '{"reply":"Hello! What should I do with your files?","actions":[]}',
        ]
    else:
        head += [
            f"- Lookups (read, search, list{', web' if s.web_search else ''}) come back to you with their "
            f"results; you have {b.lookup_rounds} lookup round(s), then give the final answer with the changes.",
            "- Do not mix lookups and changes in one answer: look first, change after.",
            "- For a summary or an answer about files, read them first, then reply with what they say.",
        ]
    if b.tier == "large":
        head.append("- For bigger tasks plan the steps, then do them all in one answer (several actions).")
    return "\n".join(head)


def state_block(folder: str, snapshot: str, editor: str, memory: str) -> str:
    parts = [f"Open folder: {folder}", "Contents (folders end with /):", snapshot]
    if editor:
        parts += ["", editor]
    if memory:
        parts += ["", memory]
    return "\n".join(parts)


def lookup_block(results: list[str], rounds_left: int) -> str:
    tail = (f"Give your next answer as JSON ({rounds_left} lookup round(s) left)." if rounds_left > 0 else
            "No lookups left: answer now with the reply and the changes only.")
    return "Results of your lookups:\n" + "\n\n".join(results) + "\n\n" + tail


def fix_block(errors: list[str], types: list[str]) -> str:
    return ("Your last answer could not be used:\n- " + "\n- ".join(errors)
            + f"\nAllowed action types: {', '.join(types)}. Use only real names from the folder list. "
              "Answer again with ONLY the JSON object.")


GREETING = "Hi, I'm SKAI. I work in this folder: ask me to create, edit, find or tidy files here."
