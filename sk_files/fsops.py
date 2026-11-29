# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Everything sk_files does to files, inside ONE folder (the one shown in the file manager).

Every path from the model goes through Workspace.check(): it must stay inside the folder, inside a
subfolder only with the Subfolders flag, on a hidden name only with the Hidden files flag, and on a
protected place (guard.py) only after the root unlock. Writes to protected places go through the
root session; everything else runs as the user."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from .budget import Budget
from .config import Settings, cache_dir
from .guard import RootSession, protection_reason, resolve

TEXT_LIMIT = 1024 * 1024        # files bigger than this are not searched inside
RICH_FORMATS = {".pdf", ".odt", ".html", ".htm"}
RENDER_HELPER = Path(__file__).resolve().with_name("render_helper.py")
REFUSED_FORMATS = {".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".epub"}


class ActionError(Exception):
    """A request that is refused or failed: the text is shown to the user and to the model."""


class Locked(ActionError):
    pass


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


class Workspace:
    def __init__(self, folder: Path, settings: Settings, root: RootSession):
        self.folder = resolve(folder)
        self.settings = settings
        self.root = root

    # ── rules ────────────────────────────────────────────────────────────────
    def folder_lock_reason(self) -> str:
        """'' when SKAI may work here now."""
        reason = protection_reason(self.folder)
        return "" if not reason or self.root.active else reason

    def rel(self, p: Path) -> str:
        r = os.path.relpath(p, self.folder)
        return "." if r == "." else r

    def check(self, path: str, *, allow_folder_itself: bool = False) -> Path:
        if not isinstance(path, str) or not path.strip():
            raise ActionError("a path is missing")
        raw = path.strip()
        p = resolve(raw if os.path.isabs(raw) else self.folder / raw)
        if p == self.folder:
            if allow_folder_itself:
                return p
            raise ActionError("that is the open folder itself")
        if self.folder not in p.parents:
            raise ActionError(f"'{raw}' is outside the open folder {self.folder}")
        parts = Path(os.path.relpath(p, self.folder)).parts
        if len(parts) > 1 and not self.settings.subfolders:
            raise ActionError(f"'{raw}' is in a subfolder: turn on the Subfolders flag to allow it")
        if any(part.startswith(".") for part in parts) and not self.settings.hidden_files:
            raise ActionError(f"'{raw}' is a hidden file: turn on the Hidden files flag to allow it")
        reason = protection_reason(p)
        if reason and not self.root.active:
            raise Locked(f"'{raw}' is protected ({reason}): unlock with the root password first")
        return p

    def _needs_root(self, p: Path) -> bool:
        return bool(protection_reason(p)) and self.root.active

    def _visible(self, p: Path, name: str) -> bool:
        if name.startswith(".") and not self.settings.hidden_files:
            return False
        return not protection_reason(p) or self.root.active

    # ── listing ──────────────────────────────────────────────────────────────
    def _entries(self, d: Path) -> list[tuple[str, bool, int]]:
        try:
            out = []
            with os.scandir(d) as it:
                for e in it:
                    try:
                        out.append((e.name, e.is_dir(follow_symlinks=False),
                                    0 if e.is_dir(follow_symlinks=False) else e.stat(follow_symlinks=False).st_size))
                    except OSError:
                        out.append((e.name, False, 0))
            return sorted(out, key=lambda x: (not x[1], x[0].lower()))
        except PermissionError:
            if self._needs_root(d) or self.root.active:
                return sorted((tuple(x) for x in self.root.call("list", d)["entries"]),
                              key=lambda x: (not x[1], x[0].lower()))
            raise

    def snapshot(self, budget: Budget, start: Path | None = None) -> str:
        """The folder as indented lines, cut to the budget. '/' marks folders."""
        start = start or self.folder
        depth_max = budget.max_depth if self.settings.subfolders else 0
        lines: list[str] = []
        more = 0

        def walk(d: Path, depth: int):
            nonlocal more
            try:
                entries = self._entries(d)
            except OSError as e:
                lines.append("  " * depth + f"(cannot open: {e.strerror or e})")
                return
            for name, is_dir, size in entries:
                p = d / name
                if not self._visible(p, name):
                    continue
                if len(lines) >= budget.max_entries:
                    more += 1
                    continue
                if is_dir:
                    lines.append("  " * depth + name + "/")
                    if depth < depth_max:
                        walk(p, depth + 1)
                else:
                    lines.append("  " * depth + f"{name} ({human_size(size)})")

        walk(start, 0)
        if not lines:
            lines.append("(empty)")
        if more:
            lines.append(f"... and {more} more entries not shown")
        return "\n".join(lines)

    # ── reading ──────────────────────────────────────────────────────────────
    def _raw(self, p: Path, limit: int) -> bytes:
        try:
            with open(p, "rb") as f:
                return f.read(limit)
        except PermissionError:
            if self.root.active:
                return self.root.read_bytes(p, limit)
            raise

    def read_text(self, p: Path, limit: int) -> str:
        """Text of a file for the model or the editor, cut to `limit` characters."""
        if p.is_dir():
            raise ActionError(f"'{self.rel(p)}' is a folder")
        if not p.exists():
            raise ActionError(f"'{self.rel(p)}' does not exist")
        suffix = p.suffix.lower()
        if suffix == ".pdf":
            if not shutil.which("pdftotext"):
                raise ActionError("reading PDFs needs pdftotext (package poppler-utils / poppler)")
            src = p
            if not os.access(p, os.R_OK) and self.root.active:  # copy it out through the root helper
                src = cache_dir() / "read.pdf"
                src.write_bytes(self._raw(p, 50 * 1024 * 1024))
            out = subprocess.run(["pdftotext", "-layout", str(src), "-"], capture_output=True,
                                 text=True, timeout=60)
            text = out.stdout
        elif suffix == ".odt":
            try:
                with zipfile.ZipFile(p) as z:
                    xml = z.read("content.xml").decode("utf-8", "replace")
            except (zipfile.BadZipFile, KeyError, OSError) as e:
                raise ActionError(f"cannot open '{self.rel(p)}' as ODT: {e}") from e
            xml = re.sub(r"</text:(p|h)>", "\n", xml)
            text = re.sub(r"<[^>]+>", "", xml)
        else:
            data = self._raw(p, min(limit * 4, TEXT_LIMIT))
            if b"\0" in data[:4096]:
                raise ActionError(f"'{self.rel(p)}' is not a text file")
            text = data.decode("utf-8", "replace")
        if len(text) > limit:
            text = text[:limit] + f"\n[... cut: only the first {limit} characters are shown]"
        return text

    # ── writing ──────────────────────────────────────────────────────────────
    def _write_bytes(self, p: Path, data: bytes) -> None:
        if self._needs_root(p):
            self.root.write_bytes(p, data)
            return
        tmp = p.with_name(p.name + ".sk_files.tmp")
        try:
            tmp.write_bytes(data)
            if p.exists():
                shutil.copymode(p, tmp)
            os.replace(tmp, p)
        except PermissionError:
            tmp.unlink(missing_ok=True)
            if self.root.active:
                self.root.write_bytes(p, data)
                return
            raise ActionError(f"no permission to write '{self.rel(p)}'") from None

    def render(self, p: Path, content: str) -> bytes:
        """The bytes of the file: PDF/ODT/HTML made from Markdown (or HTML) by render_helper.py (Qt, in its
        own process), the rest as plain text."""
        suffix = p.suffix.lower()
        if suffix in REFUSED_FORMATS:
            raise ActionError(f"{suffix} files cannot be made here: use .odt, .pdf, .md or .txt")
        if suffix not in RICH_FORMATS:
            return content.encode("utf-8")
        try:
            out = subprocess.run([sys.executable, "-I", str(RENDER_HELPER), suffix, p.stem],
                                 input=content.encode("utf-8"), capture_output=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ActionError(f"could not make the {suffix} file: {e}") from e
        if out.returncode != 0 or not out.stdout:
            err = out.stderr.decode("utf-8", "replace").strip().splitlines()
            raise ActionError(f"could not make the {suffix} file: {err[-1] if err else 'no output'}")
        return out.stdout

    def write_file(self, p: Path, content: str) -> None:
        if p.exists() and p.is_dir():
            raise ActionError(f"'{self.rel(p)}' is a folder")
        if not p.parent.exists():
            self.mkdir(p.parent)
        self._write_bytes(p, self.render(p, content))

    def mkdir(self, p: Path) -> None:
        if self._needs_root(p):
            self.root.call("mkdir", p)
            return
        try:
            p.mkdir(parents=True, exist_ok=True)
        except PermissionError:
            raise ActionError(f"no permission to make '{self.rel(p)}'") from None

    def move(self, src: Path, dst: Path) -> None:
        if not src.exists():
            raise ActionError(f"'{self.rel(src)}' does not exist")
        if dst.exists():
            raise ActionError(f"'{self.rel(dst)}' already exists")
        if self._needs_root(src) or self._needs_root(dst):
            self.root.call("move", src, to=str(dst))
            return
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
        except PermissionError:
            raise ActionError(f"no permission to move '{self.rel(src)}'") from None

    def delete(self, p: Path) -> None:
        if not p.exists() and not p.is_symlink():
            raise ActionError(f"'{self.rel(p)}' does not exist")
        if self._needs_root(p):
            self.root.call("delete", p)
            return
        try:
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p)
            else:
                p.unlink()
        except PermissionError:
            raise ActionError(f"no permission to delete '{self.rel(p)}'") from None

    def count_inside(self, p: Path) -> int:
        if not p.is_dir():
            return 1
        return sum(len(files) + len(dirs) for _, dirs, files in os.walk(p))

    # ── groups of files ─────────────────────────────────────────────────────
    MAX_GROUP = 5000

    def glob(self, pattern: str) -> list[Path]:
        """Files (not folders) matching a pattern such as "*.jpg" or "photos/*.png"; "**" reaches every
        subfolder (only with the Subfolders flag). Every match passes the same rules as a single path."""
        pattern = (pattern or "").strip()
        if not pattern or pattern.startswith("/") or ".." in Path(pattern).parts:
            raise ActionError(f"'{pattern}' is not a pattern inside the open folder")
        if ("**" in pattern or "/" in pattern) and not self.settings.subfolders:
            raise ActionError(f"'{pattern}' reaches into subfolders: turn on the Subfolders flag to allow it")
        out = []
        for p in sorted(self.folder.glob(pattern)):
            if p.is_dir() or p.is_symlink():
                continue
            try:
                out.append(self.check(str(p)))
            except ActionError:
                continue  # hidden, protected or outside: skipped, like in the folder list
            if len(out) > self.MAX_GROUP:
                raise ActionError(f"'{pattern}' matches more than {self.MAX_GROUP} files: use a narrower pattern")
        return out

    # ── search ───────────────────────────────────────────────────────────────
    def search(self, query: str, contents: bool, max_hits: int, start: Path | None = None) -> list[str]:
        """'path' or 'path:line: text' for names (and, with contents, lines) that contain the query."""
        q = (query or "").strip().lower()
        if not q:
            raise ActionError("say what to search for")
        start = start or self.folder
        hits: list[str] = []
        for d, dirs, files in os.walk(start):
            dp = Path(d)
            visible_dirs = sorted(x for x in dirs if self._visible(dp / x, x))
            dirs[:] = visible_dirs if self.settings.subfolders else []
            for name in visible_dirs + sorted(files):
                p = dp / name
                if not self._visible(p, name):
                    continue
                if q in name.lower():
                    hits.append(self.rel(p) + ("/" if p.is_dir() else ""))
                if len(hits) >= max_hits:
                    return hits
            if not contents or not self.settings.read_contents:
                continue
            for name in sorted(files):
                p = dp / name
                if not self._visible(p, name):
                    continue
                try:
                    if p.stat().st_size > TEXT_LIMIT:
                        continue
                    data = p.read_bytes()
                except OSError:
                    continue
                if b"\0" in data[:4096]:
                    continue
                for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
                    if q in line.lower():
                        hits.append(f"{self.rel(p)}:{n}: {line.strip()[:120]}")
                        if len(hits) >= max_hits:
                            return hits
        return hits
