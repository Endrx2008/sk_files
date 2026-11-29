# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Keeps the sidebar glued to the right side of the pcmanfm / pcmanfm-qt window: it appears when a
file manager window opens, moves to the window you are using, and hides when the last one closes.

    i3        (Lite)     i3-msg: window events, then "split h" + "move window to mark"
    Hyprland  (Mantis)   hyprctl + the event socket (.socket2.sock): preselect right, or float beside
    X11       (Cinnamon and other floating window managers) xdotool + wmctrl: the sidebar follows the
              window's frame without a border of its own; if there is no room on the right, the file
              manager window is made narrower.
Neither file manager can host a side panel itself, so this is how the sidebar becomes part of it."""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess

from PyQt6.QtCore import QObject, QProcess, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QWindow
from PyQt6.QtNetwork import QLocalSocket

from . import APP_ID

log = logging.getLogger(__name__)
FM_CLASSES = ("pcmanfm", "pcmanfm-qt")


def _run(*cmd: str, timeout: float = 2) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _is_fm(cls: str | None) -> bool:
    return (cls or "").lower() in FM_CLASSES


class Attacher(QObject):
    """Base: the sidebar asks attach_now() (e.g. after "SKAI here"); the backend shows/hides it."""
    attached = pyqtSignal(bool)  # True: next to a file manager window, False: hidden (none open)

    def __init__(self, sidebar):
        super().__init__(sidebar)
        self.sb = sidebar
        self.width = sidebar.settings.width

    def start(self): ...
    def attach_now(self) -> bool:
        """Glue to the active file manager window now; False when there is none."""
        return False
    def stop(self): ...
    def floating(self) -> bool:
        """True when the sidebar must draw no frame of its own (X11 floating window managers)."""
        return False


# ── i3 ──────────────────────────────────────────────────────────────────────────────────────────
class I3Attacher(Attacher):
    def __init__(self, sidebar):
        super().__init__(sidebar)
        self.target: int | None = None
        self.side: int | None = None
        self._want_target: int | None = None
        self.proc = QProcess(self)
        self.proc.readyReadStandardOutput.connect(self._read)
        self._buf = b""

    def start(self):
        self.proc.start("i3-msg", ["-t", "subscribe", "-m", '["window"]'])
        QTimer.singleShot(300, self.attach_now)

    def stop(self):
        self.proc.kill()

    def _cmd(self, command: str):
        log.debug("i3: %s", command)
        _run("i3-msg", command)

    def _tree_windows(self):
        try:
            tree = json.loads(_run("i3-msg", "-t", "get_tree", timeout=3) or "{}")
        except ValueError:
            return []
        out = []

        def walk(n):
            props = n.get("window_properties") or {}
            if n.get("window"):
                out.append((n["id"], props.get("class"), n.get("focused"), n.get("floating", ""), n.get("rect")))
            for c in n.get("nodes", []) + n.get("floating_nodes", []):
                walk(c)
        walk(tree)
        return out

    def _read(self):
        self._buf += bytes(self.proc.readAllStandardOutput())
        *lines, self._buf = self._buf.split(b"\n")
        for line in lines:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            con = ev.get("container") or {}
            cls = (con.get("window_properties") or {}).get("class")
            change = ev.get("change")
            if cls == APP_ID or (cls or "").lower() == APP_ID:
                if change == "new":
                    self.side = con["id"]
                    self._arrange()
                elif change == "close":
                    self.side = None
                continue
            if not _is_fm(cls):
                continue
            if change == "new":
                self.sb.follow_fm = True  # a new file manager window brings a closed sidebar back
            if change in ("new", "focus") and con["id"] != self.target and self.sb.follow_fm:
                self._attach(con["id"])
            elif change == "close" and con["id"] == self.target:
                self.target = None
                others = [w for w in self._tree_windows() if _is_fm(w[1])]
                if others:
                    self._attach(others[0][0])
                else:
                    self.sb.hide()
                    self.attached.emit(False)

    def attach_now(self) -> bool:
        fms = [w for w in self._tree_windows() if _is_fm(w[1])]
        if not fms:
            return False
        focused = [w for w in fms if w[2]]
        self._attach((focused or fms)[0][0])
        return True

    def _attach(self, con_id: int):
        self.target = con_id
        if self.sb.isVisible() and self.side:
            self.sb.hide()  # i3 removes its container; it comes back next to the new target
            self.side = None
        self._cmd(f"[con_id={con_id}] focus, split h")
        self.sb.show()
        self.attached.emit(True)

    def _arrange(self):
        if not self.side or not self.target:
            return
        info = {w[0]: w for w in self._tree_windows()}
        t = info.get(self.target)
        if t and "on" in str(t[3]):  # the file manager floats: float beside it
            r = t[4] or {}
            self._cmd(f"[con_id={self.side}] floating enable, border none, "
                      f"resize set {self.width} px {r.get('height', 600)} px, "
                      f"move position {r.get('x', 0) + r.get('width', 0)} px {r.get('y', 0)} px")
        else:
            self._cmd(f"[con_id={self.side}] border pixel 1, resize set width {self.width} px")
        self._cmd(f"[con_id={self.target}] focus")


# ── Hyprland ────────────────────────────────────────────────────────────────────────────────────
class HyprAttacher(Attacher):
    def __init__(self, sidebar):
        super().__init__(sidebar)
        self.target: str | None = None
        self.side: str | None = None
        self.sock = QLocalSocket(self)
        self.sock.readyRead.connect(self._read)
        self._buf = b""
        self.timer = QTimer(self)  # floating file manager windows send no move event: poll them
        self.timer.timeout.connect(self._follow_floating)

    @staticmethod
    def _socket_path() -> str:
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
        for base in (os.environ.get("XDG_RUNTIME_DIR", "") + "/hypr", "/tmp/hypr"):
            p = f"{base}/{sig}/.socket2.sock"
            if os.path.exists(p):
                return p
        return ""

    def start(self):
        path = self._socket_path()
        if path:
            self.sock.connectToServer(path)
        QTimer.singleShot(300, self.attach_now)

    def stop(self):
        self.timer.stop()
        self.sock.abort()

    def _ctl(self, *batch: str):
        log.debug("hyprctl: %s", batch)
        _run("hyprctl", "--batch", " ; ".join(batch))

    def _clients(self) -> list[dict]:
        try:
            return json.loads(_run("hyprctl", "clients", "-j") or "[]")
        except ValueError:
            return []

    def _read(self):
        self._buf += bytes(self.sock.readAll())
        *lines, self._buf = self._buf.split(b"\n")
        for raw in lines:
            name, _, data = raw.decode("utf-8", "replace").partition(">>")
            if name == "openwindow":
                addr, _ws, cls, _title = (data.split(",", 3) + ["", "", ""])[:4]
                addr = "0x" + addr
                if cls == APP_ID:
                    self.side = addr
                    self._arrange()
                elif _is_fm(cls):
                    self.sb.follow_fm = True  # a new file manager window brings a closed sidebar back
                    self._attach(addr)
            elif name == "activewindowv2":
                addr = "0x" + data
                c = next((c for c in self._clients() if c.get("address") == addr), None)
                if c and _is_fm(c.get("class")) and addr != self.target and self.sb.follow_fm:
                    self._attach(addr)
            elif name == "closewindow":
                addr = "0x" + data
                if addr == self.side:
                    self.side = None
                elif addr == self.target:
                    self.target = None
                    others = [c for c in self._clients() if _is_fm(c.get("class"))]
                    if others:
                        self._attach(others[0]["address"])
                    else:
                        self.timer.stop()
                        self.sb.hide()
                        self.attached.emit(False)

    def attach_now(self) -> bool:
        fms = [c for c in self._clients() if _is_fm(c.get("class"))]
        if not fms:
            return False
        fms.sort(key=lambda c: c.get("focusHistoryID", 99))
        self._attach(fms[0]["address"])
        return True

    def _target(self) -> dict | None:
        return next((c for c in self._clients() if c.get("address") == self.target), None)

    def _attach(self, addr: str):
        self.target = addr
        if self.sb.isVisible():
            self.sb.hide()
            self.side = None
        t = self._target()
        if t and not t.get("floating"):
            self._ctl(f"dispatch focuswindow address:{addr}", "dispatch layoutmsg preselect r")
        self.sb.show()
        self.attached.emit(True)

    def _arrange(self):
        t = self._target()
        if not t or not self.side:
            return
        (x, y), (w, h) = t.get("at", [0, 0]), t.get("size", [800, 600])
        if t.get("floating"):
            self._ctl(f"dispatch setfloating address:{self.side}",
                      f"dispatch resizewindowpixel exact {self.width} {h},address:{self.side}",
                      f"dispatch movewindowpixel exact {x + w} {y},address:{self.side}",
                      f"dispatch focuswindow address:{self.target}")
            self.timer.start(500)
        else:
            self.timer.stop()
            self._ctl(f"dispatch resizewindowpixel exact {self.width} {h},address:{self.side}",
                      f"dispatch focuswindow address:{self.target}")

    def _follow_floating(self):
        t = self._target()
        s = next((c for c in self._clients() if c.get("address") == self.side), None)
        if not t or not s or not t.get("floating"):
            return
        want = [t["at"][0] + t["size"][0], t["at"][1]]
        if s.get("at") != want or s.get("size", [0, 0])[1] != t["size"][1]:
            self._ctl(f"dispatch resizewindowpixel exact {self.width} {t['size'][1]},address:{self.side}",
                      f"dispatch movewindowpixel exact {want[0]} {want[1]},address:{self.side}")


# ── X11 floating window managers (Cinnamon, …) ──────────────────────────────────────────────────
class X11Attacher(Attacher):
    def __init__(self, sidebar):
        super().__init__(sidebar)
        self.target: int | None = None
        self._kind: dict[int, bool] = {}    # window id -> is a normal file manager window
        self._extents: dict[int, tuple] = {}
        self._last_rect = None
        self._fixed: set = set()           # (id, geometry) already made narrower
        self._seen: set[int] = set()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    def floating(self) -> bool:
        return True

    def start(self):
        self.timer.start(400)

    def stop(self):
        self.timer.stop()

    def attach_now(self) -> bool:
        self._tick(force=True)
        return self.target is not None

    def _fm_windows(self) -> list[int]:
        ids = []
        for line in _run("xdotool", "search", "--onlyvisible", "--class", "pcmanfm").split():
            try:
                wid = int(line)
            except ValueError:
                continue
            if wid not in self._kind:
                props = _run("xprop", "-id", str(wid), "WM_CLASS", "_NET_WM_WINDOW_TYPE")
                cls = props.split("WM_CLASS", 1)[-1].lower()
                self._kind[wid] = (any(f'"{c}"' in cls for c in FM_CLASSES)
                                   and "_NET_WM_WINDOW_TYPE_DESKTOP" not in props)
            if self._kind[wid]:
                ids.append(wid)
        return ids

    def _frame(self, wid: int):
        g = {}
        for line in _run("xdotool", "getwindowgeometry", "--shell", str(wid)).splitlines():
            k, _, v = line.partition("=")
            if v.isdigit() or v.lstrip("-").isdigit():
                g[k] = int(v)
        if not {"X", "Y", "WIDTH", "HEIGHT"} <= g.keys():
            return None
        if wid not in self._extents:
            out = _run("xprop", "-id", str(wid), "_NET_FRAME_EXTENTS")
            try:
                nums = [int(n) for n in out.split("=", 1)[1].split(",")]
                self._extents[wid] = tuple(nums[:4])  # left, right, top, bottom
            except (IndexError, ValueError):
                self._extents[wid] = (0, 0, 0, 0)
        if self._extents[wid] == (0, 0, 0, 0):
            parent = self._parent_frame(wid)  # no _NET_FRAME_EXTENTS (e.g. i3): measure the frame window
            if parent:
                pg = {}
                for line in _run("xdotool", "getwindowgeometry", "--shell", str(parent)).splitlines():
                    k, _, v = line.partition("=")
                    if v.lstrip("-").isdigit():
                        pg[k] = int(v)
                if {"X", "Y", "WIDTH", "HEIGHT"} <= pg.keys():
                    return pg["X"], pg["Y"], pg["WIDTH"], pg["HEIGHT"], (
                        g["X"] - pg["X"], pg["X"] + pg["WIDTH"] - g["X"] - g["WIDTH"],
                        g["Y"] - pg["Y"], pg["Y"] + pg["HEIGHT"] - g["Y"] - g["HEIGHT"])
        l, r, t, b = self._extents[wid]
        # xdotool reports the client area; the frame is around it
        return g["X"] - l, g["Y"] - t, g["WIDTH"] + l + r, g["HEIGHT"] + t + b, (l, r, t, b)

    @staticmethod
    def _parent_frame(wid: int) -> int | None:
        """The window manager's frame around a window (None when it is a direct child of the root)."""
        out = _run("xwininfo", "-tree", "-id", str(wid))
        root = parent = None
        for line in out.splitlines():
            if "Root window id:" in line:
                root = line.split(":")[1].split()[0]
            elif "Parent window id:" in line:
                parent = line.split(":")[1].split()[0]
        if not parent or parent == root:
            return None
        try:
            return int(parent, 16)
        except ValueError:
            return None

    def _tick(self, force: bool = False):
        ids = self._fm_windows()
        if set(ids) - self._seen and self._seen is not None:
            self.sb.follow_fm = True  # a new file manager window brings a closed sidebar back
        self._seen = set(ids)
        if not self.sb.follow_fm and not force:
            return
        if not ids:
            if self.target is not None:
                self.target = None
                self.sb.hide()
                self.attached.emit(False)
            return
        try:
            active = int(_run("xdotool", "getactivewindow").strip() or 0)
        except ValueError:
            active = 0
        new_target = active if active in ids else (self.target if self.target in ids else None)
        if new_target is None:
            new_target = ids[-1] if force or self.target is None else None
        if new_target is None:
            return
        changed = new_target != self.target
        self.target = new_target
        fr = self._frame(new_target)
        if fr is None:
            return
        x, y, w, h, ext = fr
        screen = QGuiApplication.screenAt(self.sb.pos()) or QGuiApplication.primaryScreen()
        for s in QGuiApplication.screens():
            if s.geometry().contains(x + w // 2, y + h // 2):
                screen = s
        area = screen.availableGeometry()
        if x + w + self.width > area.right() + 1 and (new_target, x, y, w, h) not in self._fixed:
            new_w = max(400, area.right() + 1 - self.width - x) - ext[0] - ext[1]
            _run("wmctrl", "-ir", hex(new_target), "-b", "remove,maximized_vert,maximized_horz")
            _run("xdotool", "windowsize", str(new_target), str(new_w), str(h - ext[2] - ext[3]))
            fr2 = self._frame(new_target)
            if fr2:
                x, y, w, h, _ = fr2
            self._fixed.add((new_target, x, y, w, h))
        rect = (x + w, y, self.width, h)
        if changed or force or rect != self._last_rect or not self.sb.isVisible():
            self._last_rect = rect
            if changed or self.sb.windowHandle() is None:
                self.sb.show()
                fm = QWindow.fromWinId(new_target)
                self.sb.windowHandle().setTransientParent(fm)  # stacks and minimises with pcmanfm
            self.sb.setGeometry(*rect)
            if not self.sb.isVisible():
                self.sb.show()
            self.attached.emit(True)


def make_attacher(sidebar) -> Attacher | None:
    """The backend for this session, or None (standalone window).
    SK_FILES_ATTACH=i3|hyprland|x11|none forces one (for tests or unusual setups)."""
    forced = os.environ.get("SK_FILES_ATTACH", "").lower()
    if forced:
        return {"i3": I3Attacher, "hyprland": HyprAttacher, "x11": X11Attacher}.get(forced, lambda s: None)(sidebar)
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") and shutil.which("hyprctl"):
        return HyprAttacher(sidebar)
    if os.environ.get("WAYLAND_DISPLAY") and QGuiApplication.platformName().startswith("wayland"):
        return None  # other Wayland compositors: no way to place windows
    if not os.environ.get("DISPLAY"):
        return None
    if shutil.which("i3-msg") and (os.environ.get("I3SOCK") or _run("i3-msg", "-t", "get_version").strip()):
        return I3Attacher(sidebar)
    if shutil.which("xdotool"):
        return X11Attacher(sidebar)
    log.info("xdotool is missing: the sidebar is not glued to the file manager")
    return None
