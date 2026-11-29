# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The root half of sk_files, started once with pkexec when the user unlocks a protected folder:
  pkexec /usr/bin/python3 -I root_helper.py
It reads one JSON request per line on stdin and writes one JSON answer per line on stdout, until
stdin closes (the sidebar quits or locks again). Standard library only, no imports from sk_files:
it runs with -I, so nothing next to it or in the current folder is loaded. The sidebar checks every
path before sending it here; this side only refuses relative paths."""

import base64
import json
import os
import shutil
import sys


def _abs(p):
    if not isinstance(p, str) or not os.path.isabs(p):
        raise ValueError("path must be absolute")
    return p


def handle(req):
    op = req.get("op")
    if op == "ping":
        return {"ok": True, "uid": os.geteuid()}
    path = _abs(req.get("path"))
    if op == "list":
        out = []
        with os.scandir(path) as it:
            for e in it:
                try:
                    out.append([e.name, e.is_dir(follow_symlinks=False), e.stat(follow_symlinks=False).st_size])
                except OSError:
                    out.append([e.name, False, 0])
        return {"ok": True, "entries": out}
    if op == "read":
        limit = int(req.get("limit", 65536))
        with open(path, "rb") as f:
            data = f.read(limit)
        return {"ok": True, "data": base64.b64encode(data).decode()}
    if op == "write":
        data = base64.b64decode(req.get("data", ""))
        tmp = path + ".sk_files.tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        if os.path.exists(path):
            st = os.stat(path)
            os.chmod(tmp, st.st_mode & 0o7777)
            os.chown(tmp, st.st_uid, st.st_gid)
        os.replace(tmp, path)
        return {"ok": True}
    if op == "mkdir":
        os.makedirs(path, exist_ok=True)
        return {"ok": True}
    if op == "move":
        dst = _abs(req.get("to"))
        if os.path.exists(dst):
            raise FileExistsError(dst)
        shutil.move(path, dst)
        return {"ok": True}
    if op == "delete":
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.remove(path)
        return {"ok": True}
    raise ValueError(f"unknown op {op!r}")


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            answer = handle(json.loads(line))
        except Exception as e:  # every failure goes back as text, the helper keeps running
            answer = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        sys.stdout.write(json.dumps(answer) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
