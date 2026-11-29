# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""One SKAI turn, without Qt: the model answers with JSON actions, sk_files checks them, runs the
lookups (read/search/list/web) and gives their results back for a few rounds (fewer for small
models), and returns the checked changes. The sidebar runs the changes (it asks Yes/No first where
needed) and builds the report of what REALLY happened."""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

from . import ollama, prompts, web
from .budget import Budget
from .fsops import REFUSED_FORMATS, RICH_FORMATS, ActionError, Workspace

log = logging.getLogger(__name__)

try:  # SKAI_ Memory, shared by all SKAI apps (comes with the sk-notes package); optional
    import skai_memory_bridge as _bridge
except ImportError:
    _bridge = None

_SYNONYMS = {"write": "create", "new": "create", "make": "create", "rename": "move", "remove": "delete",
             "rm": "delete", "find": "search", "ls": "list", "update": "edit", "modify": "edit",
             "makedir": "mkdir", "folder": "mkdir", "cat": "read", "cd": "enter", "go": "enter", "open": "enter",
             "enter_folder": "enter", "move_all": "move_many", "mv_many": "move_many",
             "delete_all": "delete_many", "remove_many": "delete_many", "rm_many": "delete_many"}
_PATH_KEYS = ("path", "name", "file", "filename", "folder")


@dataclass
class Change:
    """A checked change, ready to run."""
    type: str
    path: Path
    content: str | None = None      # create / edit: the new full text
    to: Path | None = None          # move
    overwrites: bool = False        # create/edit on a file that exists: ask first
    old_text: str = ""              # what is replaced (for the confirmation)
    files: list = field(default_factory=list)  # move_many / delete_many: the files of the group


@dataclass
class Plan:
    reply: str
    changes: list[Change] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)   # lookup results the model did not get to use
    problems: list[str] = field(default_factory=list)  # actions refused by the checks


def parse(text: str):
    """(reply, actions) from the model's text; actions is None when it is not JSON at all."""
    data = None
    try:
        data = json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                data = json.loads(m.group(0))
            except ValueError:
                data = None
    if data is None:
        return text.strip(), None
    if isinstance(data, list):
        return "", [a for a in data if isinstance(a, dict)]
    if not isinstance(data, dict):
        return str(data), []
    if "type" in data and "actions" not in data:  # a bare action without the wrapper
        return "", [data]
    actions = data.get("actions", data.get("action"))
    if isinstance(actions, dict):
        actions = [actions]
    if not isinstance(actions, list):
        actions = _salvage(data)  # small models break the key names: look for actions anywhere
    reply = data.get("reply", data.get("message", data.get("answer", "")))
    return str(reply or "").strip(), [a for a in actions if isinstance(a, dict)]


_KNOWN = {"create", "edit", "move", "mkdir", "delete", "read", "search", "list", "web", "enter", "move_many",
          "delete_many"} | set(_SYNONYMS)


def _salvage(data) -> list[dict]:
    """Actions from a JSON whose keys a small model garbled, e.g.
    {"reply": "..", "actions}:[{": "create", "path": "a.md", "content": ".."}."""
    found: list[dict] = []

    def walk(x, top=False):
        if isinstance(x, list):
            for y in x:
                walk(y)
        elif isinstance(x, dict):
            if "type" in x and str(x["type"]).lower() in _KNOWN:
                found.append(x)
                return
            if any(k in x for k in ("path", "from", "query", "pattern")):
                kinds = [v for k, v in x.items() if k not in ("path", "content", "from", "to", "query", "reply", "pattern")
                         and isinstance(v, str) and v.lower() in _KNOWN]
                if kinds:
                    found.append({k: v for k, v in x.items() if k != "reply"} | {"type": kinds[0]})
                    return
            for k, v in x.items():
                if k != "reply":
                    walk(v)

    walk(data, top=True)
    return found


def _norm(a: dict) -> dict:
    a = dict(a)
    t = str(a.get("type", a.get("action", ""))).strip().lower()
    a["type"] = _SYNONYMS.get(t, t)
    if "path" not in a:
        for k in _PATH_KEYS:
            if k in a and isinstance(a[k], str):
                a["path"] = a[k]
                break
    if "from" not in a:
        a["from"] = a.get("src", a.get("old_path", a.get("path")))
    if "to" not in a:
        a["to"] = a.get("dst", a.get("new_path", a.get("new_name")))
    if "content" not in a and "text" in a:
        a["content"] = a["text"]
    if isinstance(a.get("content"), list):
        a["content"] = "\n".join(str(x) for x in a["content"])
    return a


class _Pending:
    """What the actions checked so far will have done when they run, in order: files made or moved
    (with their text, or the file they come from), folders made, paths moved away or deleted. Each
    action is checked against this, so "create a.md, move a.md into docs/, rename b.txt" passes as one
    answer even though a.md does not exist yet when the answer arrives."""

    def __init__(self, root: Path):
        self.root = root
        self.files: dict[Path, tuple] = {}  # path -> ("text", str) | ("disk", original path)
        self.dirs: set[Path] = set()
        self.gone: set[Path] = set()

    def _is_gone(self, p: Path) -> bool:
        if p in self.files or p in self.dirs:
            return False
        return any(g == p or g in p.parents for g in self.gone)

    def exists(self, p: Path) -> bool:
        if p in self.files or p in self.dirs:
            return True
        return False if self._is_gone(p) else p.exists()

    def is_dir(self, p: Path) -> bool:
        if p in self.dirs:
            return True
        if p in self.files or self._is_gone(p):
            return False
        return p.is_dir()

    def is_file(self, p: Path) -> bool:
        if p in self.files:
            return True
        if p in self.dirs or self._is_gone(p):
            return False
        return p.is_file()

    def made_here(self, p: Path) -> bool:
        """True for a file written by an earlier action of this answer (not one of the user's)."""
        return self.files.get(p, ("",))[0] == "text"

    def text_of(self, p: Path):
        """The text an earlier action gives this file, or the disk file it comes from."""
        return self.files.get(p)

    def _parents(self, p: Path):
        for q in p.parents:
            if q == self.root or self.root not in q.parents:
                break
            if not self.exists(q):
                self.dirs.add(q)  # writing and moving make the missing folders

    def add_file(self, p: Path, origin: tuple):
        self._parents(p)
        self.gone.discard(p)
        self.files[p] = origin

    def add_dir(self, p: Path):
        self._parents(p)
        self.gone.discard(p)
        self.dirs.add(p)

    def remove(self, p: Path):
        self.files.pop(p, None)
        self.dirs.discard(p)
        self.gone.add(p)

    def move(self, src: Path, dst: Path):
        if self.is_dir(src):
            self.remove(src)
            self.add_dir(dst)
        else:
            origin = self.files.get(src, ("disk", src))
            self.remove(src)
            self.add_file(dst, origin)

    def pending_matches(self, ws, pattern: str) -> list[Path]:
        """Files made by earlier actions that the pattern also matches."""
        from fnmatch import fnmatch
        out = []
        for p in self.files:
            rel = ws.rel(p)
            if "/" in pattern or "**" in pattern:
                ok = fnmatch(rel, pattern.replace("**/", "*").replace("**", "*"))
            else:
                ok = "/" not in rel and fnmatch(rel, pattern)
            if ok:
                out.append(p)
        return out


class Agent:
    def __init__(self, host: str, model: str, budget: Budget, ws: Workspace):
        self.host, self.model, self.budget, self.ws = host, model, budget, ws
        self.history: list[tuple[str, str]] = []
        self.cancel = threading.Event()
        self._memory = None
        self._memory_opened = False
        self._pending = _Pending(ws.folder)

    # ── shared memory ────────────────────────────────────────────────────────
    def _mem(self):
        if not self._memory_opened:
            self._memory_opened = True
            self._memory = _bridge.open_memory("sk_files") if _bridge else None
        return self._memory

    def recall(self, question: str) -> str:
        mem = self._mem()
        return _bridge.recall_text(mem, question, k=self.budget.memory_hits) if mem else ""

    def remember(self, question: str, reply: str) -> None:
        mem = self._mem()
        if mem:
            _bridge.remember_turn(mem, "sk_files", question, reply)

    # ── checking ─────────────────────────────────────────────────────────────
    def check(self, actions: list[dict]):
        """(lookups, changes, errors)."""
        allowed = prompts.allowed_types(self.ws.settings)
        lookups: list[dict] = []
        changes: list[Change] = []
        errors: list[str] = []
        if len(actions) > self.budget.max_actions:
            errors.append(f"too many actions ({len(actions)}): at most {self.budget.max_actions}")
            actions = actions[: self.budget.max_actions]
        self._pending = _Pending(self.ws.folder)
        for raw in actions:
            a = _norm(raw)
            t = a["type"]
            try:
                if t not in allowed:
                    if t in ("delete", "delete_many"):
                        raise ActionError("deleting is turned off (Delete flag)")
                    if t == "read":
                        raise ActionError("reading file contents is turned off (Read contents flag)")
                    if t == "web":
                        raise ActionError("web search is turned off (Web flag)")
                    raise ActionError(f"unknown action type {t!r}")
                if t in ("search", "web"):
                    if not str(a.get("query", "")).strip():
                        raise ActionError(f"{t}: the query is missing")
                    lookups.append(a)
                elif t == "list":
                    a["_path"] = self.ws.check(a.get("path") or ".", allow_folder_itself=True)
                    lookups.append(a)
                elif t == "read":
                    p = self.ws.check(a.get("path"))
                    if not p.is_file():
                        raise ActionError(f"read: '{a.get('path')}' is not an existing file")
                    a["_path"] = p
                    lookups.append(a)
                else:
                    changes.append(self._check_change(t, a))
            except ActionError as e:
                errors.append(str(e))
        return lookups, changes, errors

    def _check_change(self, t: str, a: dict) -> Change:
        pend = self._pending
        if t == "enter":
            return self._check_enter(a.get("path"))
        if t in ("move_many", "delete_many"):
            pattern = str(a.get("pattern") or a.get("path") or a.get("from") or "")
            files = [f for f in self.ws.glob(pattern) if pend.exists(f)]
            for f in pend.pending_matches(self.ws, pattern):
                if f not in files:
                    try:
                        files.append(self.ws.check(str(f)))
                    except ActionError:
                        continue
            if not files:
                raise ActionError(f"{t}: nothing matches '{pattern}'")
            if t == "delete_many":
                for f in files:
                    pend.remove(f)
                return Change("delete_many", self.ws.folder, files=files)
            dest = self.ws.check(str(a.get("to") or ""))
            if pend.exists(dest) and not pend.is_dir(dest):
                raise ActionError(f"move_many: '{a.get('to')}' is a file, not a folder")
            files = [f for f in files if f.parent != dest]
            if not files:
                raise ActionError(f"move_many: every file of '{pattern}' is already in '{a.get('to')}'")
            clash = [f.name for f in files if pend.exists(dest / f.name)]
            if clash:
                raise ActionError(f"move_many: '{a.get('to')}' already has {', '.join(clash[:5])}")
            if not pend.exists(dest):
                pend.add_dir(dest)
            for f in files:
                pend.move(f, dest / f.name)
            return Change("move_many", self.ws.folder, to=dest, files=files)
        if t == "move":
            src = self.ws.check(a.get("from"))
            dst = self.ws.check(a.get("to"))
            if not pend.exists(src):
                raise ActionError(f"move: '{a.get('from')}' does not exist")
            if pend.exists(dst):
                raise ActionError(f"move: '{a.get('to')}' already exists")
            pend.move(src, dst)
            return Change("move", src, to=dst)
        p = self.ws.check(a.get("path"))
        if t == "mkdir":
            if pend.exists(p):
                raise ActionError(f"mkdir: '{a.get('path')}' already exists")
            pend.add_dir(p)
            return Change("mkdir", p)
        if t == "delete":
            if not pend.exists(p):
                raise ActionError(f"delete: '{a.get('path')}' does not exist")
            pend.remove(p)
            return Change("delete", p)
        # create / edit
        if pend.is_dir(p):
            raise ActionError(f"{t}: '{a.get('path')}' is a folder")
        origin = pend.text_of(p)  # set when an earlier action of this answer made or moved this file
        content = a.get("content")
        if t == "edit" and content is None and "find" in a:
            if not pend.is_file(p):
                raise ActionError(f"edit: '{a.get('path')}' does not exist")
            if p.suffix.lower() in RICH_FORMATS - {".html", ".htm"}:
                raise ActionError(f"edit: give the whole new content for {p.suffix} files")
            if origin and origin[0] == "text":
                old = origin[1]
            else:
                old = self.ws.read_text(origin[1] if origin else p, 10 ** 7)
            find = str(a.get("find", ""))
            if not find or find not in old:
                raise ActionError(f"edit: the text to find is not in '{a.get('path')}'")
            content = old.replace(find, str(a.get("replace", "")))
        if not isinstance(content, str):
            raise ActionError(f"{t}: the content is missing")
        if p.suffix.lower() in REFUSED_FORMATS:
            raise ActionError(f"{t}: {p.suffix} files cannot be made here: use .odt, .pdf, .md or .txt")
        exists = pend.exists(p)
        if t == "edit" and not exists:
            t = "create"
        # replacing a file this same answer has just made is not touching one of the user's files
        overwrites = exists and not pend.made_here(p)
        old_text = ""
        if overwrites:
            try:
                old_text = self.ws.read_text(origin[1] if origin else p, 2000)
            except ActionError:
                old_text = "(not text)"
        pend.add_file(p, ("text", content))
        return Change(t, p, content=content, overwrites=overwrites, old_text=old_text)

    def _check_enter(self, raw) -> Change:
        """A request to open a subfolder of the open folder (never a way up or out)."""
        from .guard import protection_reason, resolve
        if not isinstance(raw, str) or not raw.strip():
            raise ActionError("enter: the subfolder is missing")
        p = resolve(self.ws.folder / raw.strip())
        if self.ws.folder not in p.parents:
            raise ActionError(f"enter: '{raw}' is not a subfolder of the open folder (going up is for the user)")
        if not self._pending.is_dir(p):
            raise ActionError(f"enter: '{raw}' is not an existing folder")
        parts = Path(self.ws.rel(p)).parts
        if any(x.startswith(".") for x in parts) and not self.ws.settings.hidden_files:
            raise ActionError(f"enter: '{raw}' is hidden (Hidden files flag)")
        if protection_reason(p) and not self.ws.root.active:
            raise ActionError(f"enter: '{raw}' is protected")
        return Change("enter", p)

    # ── lookups ──────────────────────────────────────────────────────────────
    def run_lookup(self, a: dict) -> str:
        b, ws = self.budget, self.ws
        t = a["type"]
        try:
            if t == "read":
                return f"[read {ws.rel(a['_path'])}]\n" + ws.read_text(a["_path"], b.max_read_chars)
            if t == "list":
                return f"[list {ws.rel(a['_path'])}]\n" + ws.snapshot(b, a["_path"])
            if t == "search":
                contents = bool(a.get("contents", True)) and ws.settings.read_contents
                hits = ws.search(str(a["query"]), contents, b.max_search_hits)
                return f"[search '{a['query']}']\n" + ("\n".join(hits) if hits else "nothing found")
            if t == "web":
                return f"[web '{a['query']}']\n" + web.search(str(a["query"]), 3 if b.tier == "small" else 5)
        except (ActionError, OSError) as e:
            return f"[{t} failed] {e}"
        return f"[{t}] not a lookup"

    # ── one turn (worker thread) ─────────────────────────────────────────────
    def _messages(self, question: str, editor: str, memory: str, extra: list[str]) -> list[dict]:
        state = prompts.state_block(str(self.ws.folder), self.ws.snapshot(self.budget), editor, memory)
        system = prompts.system_prompt(self.ws.settings, self.budget) + "\n\n" + state
        if extra:
            system += "\n\n" + "\n\n".join(extra)
        msgs = [{"role": "system", "content": system}]
        for q, r in self.history[-self.budget.history_turns:]:
            msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": json.dumps({"reply": r, "actions": []})}]
        msgs.append({"role": "user", "content": question})  # the user's own words, last and alone
        return msgs

    def _ask(self, msgs: list[dict]) -> str:
        return ollama.chat(self.host, self.model, msgs, num_ctx=self.budget.num_ctx,
                           num_predict=self.budget.num_predict, cancel=self.cancel)

    def think(self, question: str, editor: str = "") -> Plan:
        """Blocking (run it in a QThread). Raises ollama.OllamaError."""
        self.cancel.clear()
        memory = self.recall(question)
        extra: list[str] = []
        fixed = False
        rounds = 0
        last_results: list[str] = []
        types = prompts.allowed_types(self.ws.settings)
        while True:
            text = self._ask(self._messages(question, editor, memory, extra))
            log.info("model answer (%d chars)", len(text))
            reply, actions = parse(text)
            if actions is None:
                if not fixed:
                    fixed = True
                    extra.append(prompts.fix_block(["it was not a JSON object"], types))
                    continue
                return Plan(reply=reply)
            lookups, changes, errors = self.check(actions)
            if errors and not fixed:
                fixed = True
                extra.append(prompts.fix_block(errors, types))
                continue
            if lookups and rounds < self.budget.lookup_rounds and not changes:
                rounds += 1
                last_results = [self.run_lookup(a) for a in lookups]
                extra.append(prompts.lookup_block(last_results, self.budget.lookup_rounds - rounds))
                continue
            notes = [self.run_lookup(a) for a in lookups]  # no rounds left: show them to the user
            if self.budget.tier == "small" and not changes and not notes and last_results:
                notes = last_results  # small models often do not repeat what they read: show it
            return Plan(reply=reply, changes=changes, notes=notes, problems=errors)

    def finish(self, question: str, reply: str) -> None:
        self.history.append((question, reply[:600]))
        self.remember(question, reply)
