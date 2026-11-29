# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which folders are protected, and the root session that unlocks them.

Protected (SKAI can neither see nor change them until the root password is given):
  - everything outside your home;
  - the hidden folders and files directly in your home (~/.ssh, ~/.config, ~/.local, ~/.bashrc …):
    settings, keys and passwords live there;
  - a few names that hold keys or passwords wherever they are (.ssh, .gnupg, keyrings …).
Paths are resolved first, so a link cannot lead around the rule."""

from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

log = logging.getLogger(__name__)

SENSITIVE_NAMES = {".ssh", ".gnupg", ".password-store", "keyrings", ".pki", ".mozilla",
                   ".thunderbird", ".docker", ".kube", ".aws", ".netrc", ".git-credentials"}
HELPER = Path(__file__).resolve().with_name("root_helper.py")


def home() -> Path:
    return Path.home().resolve()


def resolve(path: Path | str) -> Path:
    return Path(os.path.realpath(os.path.expanduser(str(path))))


def protection_reason(path: Path | str) -> str:
    """'' when the path is free, otherwise why it is protected (shown to the user)."""
    p = resolve(path)
    h = home()
    if p != h and h not in p.parents:
        return "outside your home folder"
    rel = p.relative_to(h).parts
    if rel and rel[0].startswith("."):
        return "a hidden settings folder of your home"
    for part in rel:
        if part in SENSITIVE_NAMES:
            return f"a folder with keys or passwords ({part})"
    return ""


class RootError(Exception):
    pass


class RootSession:
    """One pkexec'd root_helper.py for the whole unlocked session (one password, not one per file)."""

    def __init__(self):
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    @property
    def active(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> None:
        """Blocking: waits while the system asks for the password. Run it off the UI thread."""
        if self.active:
            return
        try:
            self._proc = subprocess.Popen(
                ["pkexec", sys.executable, "-I", str(HELPER)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        except FileNotFoundError as e:
            raise RootError("pkexec is not installed (package polkit / pkexec).") from e
        try:
            answer = self._ask({"op": "ping"})
        except RootError:
            code = self._proc.poll()
            err = (self._proc.stderr.read() or "").strip() if self._proc.stderr else ""
            self._proc = None
            if code in (126, 127):
                raise RootError("The password was not given or not accepted.") from None
            raise RootError(err or "The root helper did not start.") from None
        if answer.get("uid") != 0:
            self.stop()
            raise RootError("The helper is not running as root.")
        log.info("root session started")

    def stop(self) -> None:
        if self._proc is not None:
            try:
                self._proc.stdin.close()
                self._proc.wait(timeout=3)
            except Exception:
                self._proc.kill()
            self._proc = None
            log.info("root session ended")

    def _ask(self, req: dict) -> dict:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                raise RootError("The root session is closed.")
            try:
                self._proc.stdin.write(json.dumps(req) + "\n")
                self._proc.stdin.flush()
                line = self._proc.stdout.readline()
            except (OSError, ValueError) as e:
                raise RootError(str(e)) from e
        if not line:
            raise RootError("The root helper stopped.")
        return json.loads(line)

    def call(self, op: str, path: Path, **extra) -> dict:
        answer = self._ask({"op": op, "path": str(path), **extra})
        if not answer.get("ok"):
            raise OSError(answer.get("error", "root helper error"))
        return answer

    # file helpers used by fsops
    def read_bytes(self, path: Path, limit: int) -> bytes:
        return base64.b64decode(self.call("read", path, limit=limit)["data"])

    def write_bytes(self, path: Path, data: bytes) -> None:
        self.call("write", path, data=base64.b64encode(data).decode())
