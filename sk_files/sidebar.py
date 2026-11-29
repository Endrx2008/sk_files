# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The SKAI sidebar: a narrow window on the right edge of the screen, for the folder the file
manager passed (right click → "SKAI here"). Tabs: Chat (SKAI), Editor, Search."""

from __future__ import annotations

import html
import logging
from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QCheckBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
                             QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from . import budget as budget_mod
from . import ollama, prompts
from .agent import Agent, Change, Plan
from .config import Settings, load_theme, suite_ollama
from .fsops import ActionError, Workspace
from .guard import RootError, RootSession, protection_reason, resolve
from .attach import make_attacher
from .follow import FolderFollower, enable_qt_accessibility
from .theme import colours, stylesheet

log = logging.getLogger(__name__)

AI_UNAVAILABLE_TITLE = "AI unavailable"
AI_UNAVAILABLE_MESSAGE = ("AI features are disabled.\n"
                          "It looks like you turned off AI in the SKAI settings.\n"
                          "Without a selected model, SKAI cannot function.")
EDITOR_LIMIT = 5 * 1024 * 1024


class _Job(QThread):
    """Runs fn() off the UI thread; done(result) or failed(exception)."""
    done = pyqtSignal(object)
    failed = pyqtSignal(object)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        try:
            self.done.emit(self._fn())
        except Exception as e:  # noqa: BLE001 - shown as a popup by the window
            self.failed.emit(e)


class ChatInput(QPlainTextEdit):
    send = pyqtSignal()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.send.emit()
            return
        super().keyPressEvent(e)


class Sidebar(QWidget):
    def __init__(self, folder: Path, daemon: bool = False):
        super().__init__()
        self.daemon = daemon          # started at login: stays alive, shows itself next to pcmanfm
        self.follow_fm = True         # False after the user closed it, until a new pcmanfm window opens
        self._pending_folder: Path | None = None
        self.settings = Settings.load()
        self.theme = load_theme()
        self.c = colours(self.theme)
        self.root = RootSession()
        self.ws = Workspace(folder, self.settings, self.root)
        self.host, wanted = suite_ollama()
        self._wanted_model = wanted
        self.agent: Agent | None = None
        self.budget = budget_mod.SMALL
        self.editor_path: Path | None = None
        self._jobs: list[QThread] = []
        self._question = ""
        self.setWindowTitle("SKAI · sk_files")
        self.setStyleSheet(stylesheet(self.theme))
        self.attacher = make_attacher(self)
        if self.attacher and self.attacher.floating():
            # glued to the pcmanfm frame: no border, no taskbar entry of its own
            self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self._build()
        self._place()
        self.set_folder(folder, announce=False)
        self._connect_model()
        self.follower = FolderFollower(self)
        self.follower.folder.connect(self.follow_folder)
        self.follower.unavailable.connect(lambda why: log.info("folder not followed: %s", why))
        enable_qt_accessibility()
        self.follower.start()

    def start_attached(self) -> None:
        """Show next to pcmanfm when one is open; otherwise as a plain window (or stay hidden as daemon)."""
        if self.attacher:
            self.attacher.start()
            QTimer.singleShot(600, self._show_if_alone)
        elif not self.daemon:
            self.show()

    def _show_if_alone(self):
        if not self.isVisible() and not self.daemon:
            self._place()
            self.show()

    def bring_up(self, folder: Path | None = None):
        """"SKAI here" or a second start: this folder, next to the file manager when possible."""
        self.follow_fm = True
        if folder is not None:
            self.set_folder(folder)
        if not (self.attacher and self.attacher.attach_now()):
            if not self.isVisible():
                self._place()
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def follow_folder(self, path: str):
        """The folder changed in pcmanfm."""
        p = resolve(path)
        if p == self.ws.folder:
            return
        if self.btn_stop.isEnabled():  # SKAI is answering: switch when it is done
            self._pending_folder = p
            return
        self.set_folder(p)

    # ── layout ───────────────────────────────────────────────────────────────
    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        top = QHBoxLayout()
        self.title = QLabel("SKAI")
        self.title.setObjectName("title")
        top.addWidget(self.title, 1)
        btn_folder = QPushButton("Folder…")
        btn_folder.setToolTip("Work in another folder")
        btn_folder.clicked.connect(self._choose_folder)
        top.addWidget(btn_folder)
        btn_close = QPushButton("×")
        btn_close.setToolTip("Close the sidebar (it comes back with the next file manager window)")
        btn_close.setFixedWidth(30)
        btn_close.clicked.connect(self.close)
        top.addWidget(btn_close)
        lay.addLayout(top)

        self.path_label = QLabel()
        self.path_label.setObjectName("muted")
        self.path_label.setWordWrap(False)
        lay.addWidget(self.path_label)

        self.lock_bar = QFrame()
        lb = QHBoxLayout(self.lock_bar)
        lb.setContentsMargins(6, 4, 6, 4)
        self.lock_text = QLabel()
        self.lock_text.setWordWrap(True)
        lb.addWidget(self.lock_text, 1)
        self.lock_btn = QPushButton()
        self.lock_btn.clicked.connect(self._toggle_root)
        lb.addWidget(self.lock_btn)
        lay.addWidget(self.lock_bar)

        flags = QWidget()
        fl = QVBoxLayout(flags)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(2)
        row1, row2 = QHBoxLayout(), QHBoxLayout()
        self.flag_boxes = {}
        for key, label, tip, row in (
            ("subfolders", "Subfolders", "SKAI may see and change the subfolders too", row1),
            ("read_contents", "Read contents", "SKAI may read what is inside the files", row1),
            ("hidden_files", "Hidden files", "SKAI may see names that start with a dot", row1),
            ("allow_delete", "Delete", "SKAI may delete (it always asks you first)", row2),
            ("web_search", "Web", "SKAI may search the internet (DuckDuckGo)", row2),
        ):
            box = QCheckBox(label)
            box.setToolTip(tip)
            box.setChecked(bool(getattr(self.settings, key)))
            box.toggled.connect(lambda on, k=key: self._set_flag(k, on))
            row.addWidget(box)
            self.flag_boxes[key] = box
        row1.addStretch(1)
        row2.addStretch(1)
        fl.addLayout(row1)
        fl.addLayout(row2)
        lay.addWidget(flags)

        self.model_label = QLabel("Connecting to Ollama…")
        self.model_label.setObjectName("muted")
        self.model_label.setWordWrap(True)
        lay.addWidget(self.model_label)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_chat(), "Chat")
        self.tabs.addTab(self._build_editor(), "Editor")
        self.tabs.addTab(self._build_search(), "Search")
        lay.addWidget(self.tabs, 1)

        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save)

    def _build_chat(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        self.transcript = QTextBrowser()
        self.transcript.setOpenExternalLinks(False)
        v.addWidget(self.transcript, 1)
        self.input = ChatInput()
        self.input.setPlaceholderText("Ask SKAI… (Enter sends, Shift+Enter new line)")
        self.input.setFixedHeight(70)
        self.input.send.connect(self._send)
        v.addWidget(self.input)
        h = QHBoxLayout()
        self.btn_send = QPushButton("Send")
        self.btn_send.setObjectName("primary")
        self.btn_send.clicked.connect(self._send)
        self.btn_stop = QPushButton("Stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop)
        btn_new = QPushButton("New conversation")
        btn_new.clicked.connect(self._new_conversation)
        h.addWidget(self.btn_send)
        h.addWidget(self.btn_stop)
        h.addStretch(1)
        h.addWidget(btn_new)
        v.addLayout(h)
        return w

    def _build_editor(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        self.editor_label = QLabel("No file open")
        self.editor_label.setObjectName("muted")
        v.addWidget(self.editor_label)
        self.editor = QPlainTextEdit()
        self.editor.setEnabled(False)
        v.addWidget(self.editor, 1)
        h = QHBoxLayout()
        for text, slot in (("Open…", self._open_dialog), ("New…", self._new_file), ("Save", self._save),
                           ("Export PDF", self._export_pdf), ("Close", self._close_file)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            h.addWidget(b)
        v.addLayout(h)
        return w

    def _build_search(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        h = QHBoxLayout()
        self.search_field = QLineEdit()
        self.search_field.setPlaceholderText("Name or words…")
        self.search_field.returnPressed.connect(self._search)
        h.addWidget(self.search_field, 1)
        b = QPushButton("Search")
        b.clicked.connect(self._search)
        h.addWidget(b)
        v.addLayout(h)
        self.search_inside = QCheckBox("Also inside files (all subfolders)")
        self.search_inside.setChecked(True)
        v.addWidget(self.search_inside)
        self.results = QListWidget()
        self.results.itemDoubleClicked.connect(self._open_result)
        v.addWidget(self.results, 1)
        hint = QLabel("Double click a result to open it in the editor.")
        hint.setObjectName("muted")
        v.addWidget(hint)
        return w

    def _place(self):
        """On the right edge, full height. On Wayland the compositor decides (rule for app_id skorpion-sk-files)."""
        screen = QGuiApplication.primaryScreen()
        width = max(320, min(int(self.settings.width), 700))
        if screen is None:
            self.resize(width, 800)
            return
        g = screen.availableGeometry()
        self.setGeometry(g.right() - width + 1, g.top(), width, g.height())

    # ── folder, flags, lock ──────────────────────────────────────────────────
    def set_folder(self, folder: Path, announce: bool = True):
        folder = resolve(folder)
        if not folder.is_dir():
            folder = folder.parent if folder.parent.is_dir() else Path.home()
        self.ws.folder = folder
        log.info("folder: %s", folder)
        self.title.setText(f"SKAI · {folder.name or folder}")
        fm = self.path_label.fontMetrics()
        self.path_label.setText(fm.elidedText(str(folder), Qt.TextElideMode.ElideMiddle, max(200, self.width() - 24)))
        self.path_label.setToolTip(str(folder))
        if self.agent:
            self.agent.history.clear()
        self.results.clear()
        self._refresh_lock()
        if not announce or not self.transcript.toPlainText().strip():
            self._greet()
        elif self.ws.folder_lock_reason():
            self._say("system", f"Now in {folder} — locked ({self.ws.folder_lock_reason()}): press Unlock… to let SKAI work here.")
        else:
            self._say("system", f"Now in {folder}")

    def _choose_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Work in folder", str(self.ws.folder))
        if d:
            self.set_folder(Path(d))

    def _set_flag(self, key: str, on: bool):
        setattr(self.settings, key, on)
        try:
            self.settings.save()
        except OSError as e:
            log.warning("settings not saved: %s", e)

    def _refresh_lock(self):
        reason = protection_reason(self.ws.folder)
        if self.root.active:
            self.lock_bar.setObjectName("rooted")
            self.lock_text.setText("Unlocked with the root password")
            self.lock_btn.setText("Lock again")
            self.lock_bar.show()
        elif reason:
            self.lock_bar.setObjectName("locked")
            self.lock_text.setText(f"Locked: {reason}")
            self.lock_btn.setText("Unlock…")
            self.lock_bar.show()
        else:
            self.lock_bar.hide()
        self.lock_bar.setStyleSheet(stylesheet(self.theme))  # re-apply: the object name changed
        self._update_chat_enabled()

    def _toggle_root(self):
        if self.root.active:
            self.root.stop()
            self._refresh_lock()
            self._say("system", "Locked again: protected folders are closed to SKAI.")
            return
        self.lock_btn.setEnabled(False)
        self.lock_text.setText("Waiting for the root password…")
        self._run(self.root.start, self._unlocked, self._unlock_failed)

    def _unlocked(self, _):
        self.lock_btn.setEnabled(True)
        self._refresh_lock()
        self._say("system", "Unlocked until you press Lock again or close the sidebar.")

    def _unlock_failed(self, e):
        self.lock_btn.setEnabled(True)
        self._refresh_lock()
        msg = str(e) if isinstance(e, RootError) else f"Unexpected error: {e}"
        QMessageBox.warning(self, "Not unlocked", msg)

    # ── model ────────────────────────────────────────────────────────────────
    def _connect_model(self):
        self._run(lambda: ollama.pick_model(self.host, self._wanted_model), self._model_ready, self._model_failed)

    def _model_ready(self, result):
        name, params = result
        self.budget = budget_mod.for_parameters(params)
        self.agent = Agent(self.host, name, self.budget, self.ws)
        size = f"{params / 1e9:.1f}B" if params else "size unknown"
        desc = {"small": "small model: short context, one step at a time",
                "medium": "medium model: folder tree and parts of files",
                "large": "large model: full tree, long files, several steps"}[self.budget.tier]
        self.model_label.setText(f"Model: {name} ({size}) · {desc}")
        self._update_chat_enabled()

    def _model_failed(self, e):
        self.model_label.setText("AI unavailable: Editor and Search still work.")
        self._update_chat_enabled()
        kind = getattr(e, "kind", "")
        if kind in ("unreachable", "no_model"):
            QMessageBox.warning(self, AI_UNAVAILABLE_TITLE, AI_UNAVAILABLE_MESSAGE)
        else:
            self._ai_error(e)

    def _update_chat_enabled(self):
        ok = self.agent is not None and not self.ws.folder_lock_reason()
        self.input.setEnabled(ok)
        self.btn_send.setEnabled(ok and not self.btn_stop.isEnabled())

    # ── chat ─────────────────────────────────────────────────────────────────
    def _say(self, who: str, text: str, pre: bool = False):
        colour = {"you": self.c["accent"], "SKAI": self.c["green"], "system": self.c["muted"]}.get(who, self.c["text"])
        body = html.escape(text)
        body = f"<pre style='white-space:pre-wrap'>{body}</pre>" if pre else body.replace("\n", "<br>")
        self.transcript.append(f"<p><b style='color:{colour}'>{html.escape(who)}</b><br>{body}</p>")

    def _greet(self):
        self.transcript.clear()
        reason = self.ws.folder_lock_reason()
        if reason:
            self._say("SKAI", f"This folder is locked ({reason}). Press Unlock… and give the root password "
                              "to let me work here.")
        else:
            self._say("SKAI", prompts.GREETING)

    def _new_conversation(self):
        if self.agent:
            self.agent.history.clear()
        self._greet()

    def _editor_context(self) -> str:
        if not self.editor_path or not self.settings.read_contents:
            return ""
        try:
            rel = self.ws.check(str(self.editor_path))
        except ActionError:
            return ""
        text = self.editor.toPlainText()
        limit = self.budget.max_editor_chars
        cut = text[:limit] + (f"\n[... cut at {limit} characters]" if len(text) > limit else "")
        return f"File open in the editor: {self.ws.rel(rel)}\n---\n{cut}\n---"

    def _send(self):
        q = self.input.toPlainText().strip()
        if not q or self.agent is None or self.btn_stop.isEnabled():
            return
        self.input.clear()
        self._say("you", q)
        self._say("system", "SKAI is thinking…")
        self._question = q
        self.btn_stop.setEnabled(True)
        self._update_chat_enabled()
        editor = self._editor_context()
        self._run(lambda: self.agent.think(q, editor), self._plan_ready, self._plan_failed)

    def _stop(self):
        if self.agent:
            ollama.abort(self.agent.cancel)

    def _turn_over(self):
        self.btn_stop.setEnabled(False)
        self._update_chat_enabled()
        if self._pending_folder is not None:
            p, self._pending_folder = self._pending_folder, None
            QTimer.singleShot(0, lambda: self.follow_folder(str(p)))

    def _plan_failed(self, e):
        self._turn_over()
        if getattr(e, "kind", "") == "cancelled":
            self._say("system", "Stopped.")
            return
        self._say("system", "No answer (see the message).")
        self._ai_error(e)

    def _ai_error(self, e):
        kind = getattr(e, "kind", "")
        detail = getattr(e, "detail", str(e))
        if kind in ("unreachable", "no_model"):
            QMessageBox.warning(self, AI_UNAVAILABLE_TITLE, AI_UNAVAILABLE_MESSAGE)
        elif kind == "model_missing":
            QMessageBox.warning(self, "Model missing", f"The model {detail} is not installed in Ollama any more.\n"
                                "Open SKAI Manager (Alt + F9), then press New conversation.")
            self._connect_model()
        elif kind == "timeout":
            QMessageBox.warning(self, "SKAI is too slow", f"The model stopped answering ({detail}).")
        elif kind == "server":
            QMessageBox.warning(self, "Ollama error", f"Ollama said:\n{detail}")
        elif kind == "invalid":
            QMessageBox.warning(self, "Answer not usable", f"The model's answer could not be used ({detail}).")
        else:
            log.exception("unexpected error", exc_info=e)
            QMessageBox.critical(self, "Unexpected error", f"{type(e).__name__}: {e}")

    def _plan_ready(self, plan: Plan):
        self._turn_over()
        done, not_done = [], []
        for ch in plan.changes:
            try:
                line = self._apply(ch)
                (done if line[0] else not_done).append(line[1])
            except (ActionError, OSError) as e:
                not_done.append(f"{ch.type} {self.ws.rel(ch.path)}: {e}")
        not_done += [f"refused: {p}" for p in plan.problems]
        reply = plan.reply or ("Done." if done and not not_done else "")
        report = []
        if done:
            report.append("Done:\n- " + "\n- ".join(done))
        if not_done:
            report.append("Did NOT happen:\n- " + "\n- ".join(not_done))
        if reply:
            self._say("SKAI", reply)
        if report:
            self._say("system", "\n".join(report))
        for n in plan.notes:
            self._say("system", n[:4000], pre=True)
        if not reply and not report and not plan.notes:
            self._say("SKAI", "I have nothing to add.")
        self.agent.finish(self._question, "\n".join([reply] + report))

    # ── running one change (UI thread: may ask Yes/No) ───────────────────────
    def _confirm(self, title: str, text: str, details: str = "") -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, title, text,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        if details:
            box.setDetailedText(details)
        yes = box.exec() == QMessageBox.StandardButton.Yes
        log.info("confirm %r: %s", text, "yes" if yes else "no")
        return yes

    def _apply(self, ch: Change) -> tuple[bool, str]:
        rel = self.ws.rel(ch.path)
        if ch.type == "open":
            self._open_file(ch.path)
            return True, f"opened {rel} in the editor"
        if ch.type == "mkdir":
            self.ws.mkdir(ch.path)
            return True, f"made folder {rel}/"
        if ch.type == "move":
            self.ws.move(ch.path, ch.to)
            if self.editor_path == ch.path:
                self.editor_path = ch.to
                self.editor_label.setText(self.ws.rel(ch.to))
            return True, f"moved {rel} → {self.ws.rel(ch.to)}"
        if ch.type == "delete":
            n = self.ws.count_inside(ch.path)
            what = f"the folder {rel}/ and the {n} items inside it" if ch.path.is_dir() else rel
            if not self._confirm("Delete?", f"SKAI wants to delete {what}.\nDelete it?"):
                return False, f"delete {rel}: you answered No"
            self.ws.delete(ch.path)
            if self.editor_path == ch.path:
                self._close_file(force=True)
            return True, f"deleted {rel}"
        # create / edit
        if ch.overwrites:
            dirty = self.editor_path == ch.path and self.editor.document().isModified()
            text = f"SKAI wants to replace the content of {rel}."
            if dirty:
                text += "\nYour unsaved changes in the editor will be lost."
            details = f"NOW (start):\n{ch.old_text[:1500]}\n\nNEW (start):\n{ch.content[:1500]}"
            if not self._confirm("Replace file?", text + "\nReplace it?", details):
                return False, f"change {rel}: you answered No"
        self.ws.write_file(ch.path, ch.content)
        if self.editor_path == ch.path:
            self._open_file(ch.path)
        return True, ("changed " if ch.overwrites else "created ") + rel

    # ── editor ───────────────────────────────────────────────────────────────
    def _editor_allowed(self, p: Path) -> bool:
        reason = protection_reason(p)
        if reason and not self.root.active:
            QMessageBox.warning(self, "Locked", f"{p} is protected ({reason}).\nPress Unlock… first.")
            return False
        return True

    def _ask_discard(self) -> bool:
        if self.editor_path and self.editor.document().isModified():
            return self._confirm("Unsaved changes", f"{self.editor_path.name} has unsaved changes.\nDiscard them?")
        return True

    def _open_file(self, p: Path):
        p = resolve(p)
        if not self._editor_allowed(p):
            return
        if p != self.editor_path and not self._ask_discard():
            return
        try:
            text = self.ws.read_text(p, EDITOR_LIMIT)
        except (ActionError, OSError) as e:
            QMessageBox.warning(self, "Cannot open", str(e))
            return
        self.editor_path = p
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        rich = p.suffix.lower() in (".pdf", ".odt")
        self.editor.setReadOnly(rich)
        self.editor.setEnabled(True)
        self.editor_label.setText(str(p) + ("  (text only, read-only: use Export PDF or ask SKAI)" if rich else ""))
        self.tabs.setCurrentIndex(1)

    def _open_dialog(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open file", str(self.ws.folder))
        if f:
            self._open_file(Path(f))

    def _new_file(self):
        name, ok = QInputDialog.getText(self, "New file", "Name (e.g. notes.md, list.txt, report.pdf):")
        if not ok or not name.strip():
            return
        p = resolve(self.ws.folder / name.strip())
        if not self._editor_allowed(p):
            return
        if p.exists():
            QMessageBox.warning(self, "Exists", f"{p.name} already exists.")
            return
        if p.suffix.lower() in (".pdf", ".odt"):
            # write the text as Markdown here, then Export PDF; or ask SKAI to make it
            p = p.with_suffix(".md")
        if not self._ask_discard():
            return
        try:
            self.ws.write_file(p, "")
        except (ActionError, OSError) as e:
            QMessageBox.warning(self, "Not created", str(e))
            return
        self._open_file(p)

    def _save(self):
        if not self.editor_path or self.editor.isReadOnly():
            return
        if not self._editor_allowed(self.editor_path):
            return
        try:
            self.ws.write_file(self.editor_path, self.editor.toPlainText())
        except (ActionError, OSError) as e:
            QMessageBox.warning(self, "Not saved", str(e))
            return
        self.editor.document().setModified(False)
        self.editor_label.setText(f"{self.editor_path}  (saved)")

    def _export_pdf(self):
        if not self.editor_path:
            return
        target = self.editor_path.with_suffix(".pdf")
        if target == self.editor_path:
            return
        f, _ = QFileDialog.getSaveFileName(self, "Export PDF", str(target), "PDF (*.pdf)")
        if not f:
            return
        p = resolve(f if f.lower().endswith(".pdf") else f + ".pdf")
        if not self._editor_allowed(p):
            return
        try:
            text = self.editor.toPlainText()
            if self.editor_path.suffix.lower() not in (".md", ".markdown", ".html", ".htm"):
                text = "\n".join("    " + line for line in text.splitlines())  # plain text stays as it is
            self.ws.write_file(p, text)
        except (ActionError, OSError) as e:
            QMessageBox.warning(self, "Not exported", str(e))
            return
        self.editor_label.setText(f"{self.editor_path}  (exported {p.name})")

    def _close_file(self, force: bool = False):
        if not force and not self._ask_discard():
            return
        self.editor_path = None
        self.editor.clear()
        self.editor.setEnabled(False)
        self.editor_label.setText("No file open")

    # ── search (no AI) ───────────────────────────────────────────────────────
    def _search(self):
        q = self.search_field.text().strip()
        self.results.clear()
        if not q:
            return
        if self.ws.folder_lock_reason():
            self.results.addItem("This folder is locked: press Unlock… first.")
            return
        free = Workspace(self.ws.folder, replace(self.settings, subfolders=True, read_contents=True), self.root)
        try:
            hits = free.search(q, self.search_inside.isChecked(), 500)
        except ActionError as e:
            self.results.addItem(str(e))
            return
        for h in hits or ["Nothing found."]:
            it = QListWidgetItem(h)
            it.setData(Qt.ItemDataRole.UserRole, h.split(":", 1)[0].rstrip("/") if hits else "")
            self.results.addItem(it)

    def _open_result(self, item: QListWidgetItem):
        rel = item.data(Qt.ItemDataRole.UserRole)
        if rel:
            p = self.ws.folder / rel
            if p.is_file():
                self._open_file(p)

    # ── helpers ──────────────────────────────────────────────────────────────
    def _run(self, fn, ok, fail):
        job = _Job(fn, self)
        job.done.connect(ok)
        job.failed.connect(fail)
        job.finished.connect(lambda: self._jobs.remove(job) if job in self._jobs else None)
        self._jobs.append(job)
        job.start()

    def closeEvent(self, e):
        if not self._ask_discard():
            e.ignore()
            return
        self.settings.width = self.width()
        if self.daemon:  # started at login: hide until the next file manager window or "SKAI here"
            self.follow_fm = False
            self.hide()
            e.ignore()
            return
        if self.attacher:
            self.attacher.stop()
        self.follower.stop()
        self.follower.wait(2000)
        if self.agent:
            ollama.abort(self.agent.cancel)
        self.root.stop()
        try:
            self.settings.save()
        except OSError:
            pass
        for job in list(self._jobs):
            job.wait(2000)
        e.accept()
