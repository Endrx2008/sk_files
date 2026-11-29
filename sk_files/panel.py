# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The SKAI panel (GTK 3): the column on the right of every Nemo window, or a window of its own
(python3 main.py FOLDER). Tabs: Chat (SKAI), Editor, Search. The model runs in a thread; every
widget, popup and file change happens in the GTK main thread."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import replace
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import budget as budget_mod  # noqa: E402
from . import ollama, prompts  # noqa: E402
from .agent import Agent, Change, Plan  # noqa: E402
from .config import THEME_FILE, Settings, load_theme, suite_ollama  # noqa: E402
from .fsops import ActionError, Workspace  # noqa: E402
from .guard import RootError, RootSession, protection_reason, resolve  # noqa: E402
from .theme import colours, css  # noqa: E402

log = logging.getLogger(__name__)

AI_UNAVAILABLE_TITLE = "AI unavailable"
AI_UNAVAILABLE_MESSAGE = ("AI features are disabled.\n"
                          "It looks like you turned off AI in the SKAI settings.\n"
                          "Without a selected model, SKAI cannot function.")
EDITOR_LIMIT = 5 * 1024 * 1024

# ── theme: one CSS provider for the whole process, reloaded when the launcher theme changes ─────
_provider: Gtk.CssProvider | None = None
_monitor = None
_panels: list = []


def _load_css():
    _provider.load_from_data(css(load_theme()).encode("utf-8"))
    for p in list(_panels):
        p.on_theme_changed()


def install_theme():
    global _provider, _monitor
    if _provider is not None:
        return
    _provider = Gtk.CssProvider()
    _load_css()
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(screen, _provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
    try:
        THEME_FILE.parent.mkdir(parents=True, exist_ok=True)
        _monitor = Gio.File.new_for_path(str(THEME_FILE)).monitor_file(Gio.FileMonitorFlags.NONE, None)
        _monitor.connect("changed", lambda *a: GLib.timeout_add(200, lambda: _load_css() and False))
    except GLib.Error as e:
        log.info("theme file not watched: %s", e)


_jobs = 0


def _pump():
    """Nemo runs its extensions with Python's lock held while it waits for events, so a thread of ours
    would never run. While a job is busy, give the lock away for a moment every 10 ms."""
    if _jobs <= 0:
        return False
    time.sleep(0.002)
    return True


def run_in_thread(fn, ok, fail):
    """fn() in a thread; ok(result) or fail(exception) back in the GTK main thread."""
    global _jobs

    def finish(cb, value):
        global _jobs
        _jobs -= 1
        cb(value)
        return False

    def work():
        try:
            result = fn()
        except Exception as e:  # noqa: BLE001 - shown by the panel
            GLib.idle_add(finish, fail, e)
            return
        GLib.idle_add(finish, ok, result)

    _jobs += 1
    if _jobs == 1:
        GLib.timeout_add(10, _pump)
    threading.Thread(target=work, daemon=True).start()


def _button(label: str, cb, primary: bool = False, tip: str = "") -> Gtk.Button:
    b = Gtk.Button(label=label)
    b.connect("clicked", lambda *_: cb())
    if primary:
        b.get_style_context().add_class("skai-primary")
    if tip:
        b.set_tooltip_text(tip)
    return b


def _scrolled(child, height: int = -1) -> Gtk.ScrolledWindow:
    sw = Gtk.ScrolledWindow()
    sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
    sw.get_style_context().add_class("skai-box")
    if height > 0:
        sw.set_size_request(-1, height)
    sw.add(child)
    return sw


class Panel(Gtk.Box):
    def __init__(self, folder: Path):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        install_theme()
        self.get_style_context().add_class("skai")
        self.settings = Settings.load()
        self.root = RootSession()
        self.ws = Workspace(folder, self.settings, self.root)
        self.host, self._wanted_model = suite_ollama()
        self.agent: Agent | None = None
        self.budget = budget_mod.SMALL
        self.editor_path: Path | None = None
        self.thinking = False
        self._pending_folder: Path | None = None
        self._question = ""
        self._build()
        self.set_folder(folder, announce=False)
        self._connect_model()
        _panels.append(self)
        self.connect("destroy", self._on_destroy)
        self.show_all()
        self._refresh_lock()

    # ── layout ───────────────────────────────────────────────────────────────
    def _build(self):
        top = Gtk.Box(spacing=6)
        self.title = Gtk.Label(label="SKAI", xalign=0)
        self.title.get_style_context().add_class("skai-title")
        self.title.set_ellipsize(Pango.EllipsizeMode.END)
        top.pack_start(self.title, True, True, 0)
        top.pack_start(_button("Folder…", self._choose_folder, tip="Work in another folder"), False, False, 0)
        self.pack_start(top, False, False, 0)

        self.path_label = Gtk.Label(xalign=0)
        self.path_label.get_style_context().add_class("skai-muted")
        self.path_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.pack_start(self.path_label, False, False, 0)

        self.lock_bar = Gtk.Box(spacing=6)
        self.lock_bar.set_no_show_all(True)  # Nemo calls show_all() on the column: we decide when it shows
        self.lock_text = Gtk.Label(xalign=0, wrap=True)
        self.lock_btn = _button("Unlock…", self._toggle_root)
        self.lock_bar.pack_start(self.lock_text, True, True, 0)
        self.lock_bar.pack_start(self.lock_btn, False, False, 0)
        self.pack_start(self.lock_bar, False, False, 0)

        self.flag_boxes = {}
        rows = [Gtk.Box(spacing=10), Gtk.Box(spacing=10)]
        for key, label, tip, row in (
            ("subfolders", "Subfolders", "SKAI may see and change the subfolders too", 0),
            ("read_contents", "Read contents", "SKAI may read what is inside the files", 0),
            ("hidden_files", "Hidden files", "SKAI may see names that start with a dot", 0),
            ("allow_delete", "Delete", "SKAI may delete (it always asks you first)", 1),
            ("web_search", "Web", "SKAI may search the internet (DuckDuckGo)", 1),
        ):
            box = Gtk.CheckButton(label=label)
            box.set_tooltip_text(tip)
            box.set_active(bool(getattr(self.settings, key)))
            box.connect("toggled", lambda b, k=key: self._set_flag(k, b.get_active()))
            rows[row].pack_start(box, False, False, 0)
            self.flag_boxes[key] = box
        for r in rows:
            self.pack_start(r, False, False, 0)

        self.model_label = Gtk.Label(label="Connecting to Ollama…", xalign=0, wrap=True)
        self.model_label.get_style_context().add_class("skai-muted")
        self.pack_start(self.model_label, False, False, 0)

        self.tabs = Gtk.Notebook()
        self.tabs.append_page(self._build_chat(), Gtk.Label(label="Chat"))
        self.tabs.append_page(self._build_editor(), Gtk.Label(label="Editor"))
        self.tabs.append_page(self._build_search(), Gtk.Label(label="Search"))
        self.pack_start(self.tabs, True, True, 0)

    def _build_chat(self):
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        v.set_border_width(4)
        self.transcript = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.transcript.set_left_margin(6)
        self.transcript.set_right_margin(6)
        buf = self.transcript.get_buffer()
        self._tags = {name: buf.create_tag(name, weight=Pango.Weight.BOLD) for name in ("you", "SKAI", "system")}
        self._tags["pre"] = buf.create_tag("pre", family="monospace")
        self.on_theme_changed()
        self.transcript_sw = _scrolled(self.transcript)
        v.pack_start(self.transcript_sw, True, True, 0)
        self.input = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.input.set_left_margin(4)
        self.input.connect("key-press-event", self._input_key)
        self.input.set_tooltip_text("Enter sends, Shift+Enter new line")
        v.pack_start(_scrolled(self.input, 64), False, False, 0)
        h = Gtk.Box(spacing=6)
        self.btn_send = _button("Send", self._send, primary=True)
        self.btn_stop = _button("Stop", self._stop)
        self.btn_stop.set_sensitive(False)
        h.pack_start(self.btn_send, False, False, 0)
        h.pack_start(self.btn_stop, False, False, 0)
        h.pack_end(_button("New conversation", self._new_conversation), False, False, 0)
        v.pack_start(h, False, False, 0)
        return v

    def _build_editor(self):
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        v.set_border_width(4)
        self.editor_label = Gtk.Label(label="No file open", xalign=0)
        self.editor_label.get_style_context().add_class("skai-muted")
        self.editor_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        v.pack_start(self.editor_label, False, False, 0)
        self.editor = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, monospace=True)
        self.editor.get_style_context().add_class("skai-editor")
        self.editor.set_sensitive(False)
        self.editor.connect("key-press-event", self._editor_key)
        v.pack_start(_scrolled(self.editor), True, True, 0)
        h = Gtk.Box(spacing=4)
        for text, cb in (("Open…", self._open_dialog), ("New…", self._new_file), ("Save", self._save),
                         ("Export PDF", self._export_pdf), ("Close", self._close_file)):
            h.pack_start(_button(text, cb), False, False, 0)
        v.pack_start(h, False, False, 0)
        return v

    def _build_search(self):
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        v.set_border_width(4)
        h = Gtk.Box(spacing=4)
        self.search_field = Gtk.Entry(placeholder_text="Name or words…")
        self.search_field.connect("activate", lambda *_: self._search())
        h.pack_start(self.search_field, True, True, 0)
        h.pack_start(_button("Search", self._search), False, False, 0)
        v.pack_start(h, False, False, 0)
        self.search_inside = Gtk.CheckButton(label="Also inside files (all subfolders)")
        self.search_inside.set_active(True)
        v.pack_start(self.search_inside, False, False, 0)
        self.results = Gtk.ListBox()
        self.results.connect("row-activated", self._open_result)
        v.pack_start(_scrolled(self.results), True, True, 0)
        hint = Gtk.Label(label="Double click a result to open it in the editor.", xalign=0)
        hint.get_style_context().add_class("skai-muted")
        v.pack_start(hint, False, False, 0)
        return v

    def on_theme_changed(self):
        c = colours(load_theme())
        if hasattr(self, "_tags"):
            self._tags["you"].set_property("foreground", c["accent"])
            self._tags["SKAI"].set_property("foreground", c["green"])
            self._tags["system"].set_property("foreground", c["muted"])

    # ── small helpers ────────────────────────────────────────────────────────
    def _toplevel(self):
        w = self.get_toplevel()
        return w if isinstance(w, Gtk.Window) else None

    def _message(self, title: str, text: str, kind=Gtk.MessageType.WARNING):
        d = Gtk.MessageDialog(transient_for=self._toplevel(), modal=True, message_type=kind,
                              buttons=Gtk.ButtonsType.OK, text=title)
        d.get_style_context().add_class("skai")
        d.format_secondary_text(text)
        d.run()
        d.destroy()

    def _confirm(self, title: str, text: str, details: str = "") -> bool:
        d = Gtk.MessageDialog(transient_for=self._toplevel(), modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.YES_NO, text=title)
        d.get_style_context().add_class("skai")
        d.format_secondary_text(text)
        d.set_default_response(Gtk.ResponseType.NO)
        if details:
            exp = Gtk.Expander(label="Show the old and the new text")
            tv = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
            tv.get_buffer().set_text(details)
            exp.add(_scrolled(tv, 220))
            d.get_message_area().pack_end(exp, True, True, 0)
            exp.show_all()
        no = d.get_widget_for_response(Gtk.ResponseType.NO)
        if no:
            no.grab_focus()
        yes = d.run() == Gtk.ResponseType.YES
        d.destroy()
        log.info("confirm %r: %s", text, "yes" if yes else "no")
        return yes

    @staticmethod
    def _text(view: Gtk.TextView) -> str:
        b = view.get_buffer()
        return b.get_text(b.get_start_iter(), b.get_end_iter(), True)

    # ── folder, flags, lock ──────────────────────────────────────────────────
    def set_folder(self, folder: Path, announce: bool = True):
        folder = resolve(folder)
        if not folder.is_dir():
            folder = folder.parent if folder.parent.is_dir() else Path.home()
        if folder == self.ws.folder and announce:
            return
        self.ws.folder = folder
        log.info("folder: %s", folder)
        self.title.set_text(f"SKAI · {folder.name or folder}")
        self.path_label.set_text(str(folder))
        self.path_label.set_tooltip_text(str(folder))
        if self.agent:
            self.agent.history.clear()
        for row in self.results.get_children():
            self.results.remove(row)
        self._refresh_lock()
        if not announce or not self._text(self.transcript).strip():
            self._greet()
        elif self.ws.folder_lock_reason():
            self._say("system", f"Now in {folder} — locked ({self.ws.folder_lock_reason()}): "
                                "press Unlock… to let SKAI work here.")
        else:
            self._say("system", f"Now in {folder}")

    def follow_folder(self, folder: Path):
        """The file manager shows another folder."""
        p = resolve(folder)
        if p == self.ws.folder:
            return
        if self.thinking:  # SKAI is answering: switch when it is done
            self._pending_folder = p
            return
        self.set_folder(p)

    def _choose_folder(self):
        d = Gtk.FileChooserDialog(title="Work in folder", transient_for=self._toplevel(),
                                  action=Gtk.FileChooserAction.SELECT_FOLDER)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Choose", Gtk.ResponseType.OK)
        d.set_current_folder(str(self.ws.folder))
        if d.run() == Gtk.ResponseType.OK and d.get_filename():
            self.set_folder(Path(d.get_filename()))
        d.destroy()

    def _set_flag(self, key: str, on: bool):
        setattr(self.settings, key, on)
        try:
            self.settings.save()
        except OSError as e:
            log.warning("settings not saved: %s", e)

    def _refresh_lock(self):
        ctx = self.lock_bar.get_style_context()
        ctx.remove_class("skai-locked")
        ctx.remove_class("skai-rooted")
        reason = protection_reason(self.ws.folder)
        if self.root.active:
            ctx.add_class("skai-rooted")
            self.lock_text.set_text("Unlocked with the root password")
            self.lock_btn.set_label("Lock again")
            self.lock_bar.show_all()
        elif reason:
            ctx.add_class("skai-locked")
            self.lock_text.set_text(f"Locked: {reason}")
            self.lock_btn.set_label("Unlock…")
            self.lock_bar.show_all()
        else:
            self.lock_bar.hide()
        self._update_chat_enabled()

    def _toggle_root(self):
        if self.root.active:
            self.root.stop()
            self._refresh_lock()
            self._say("system", "Locked again: protected folders are closed to SKAI.")
            return
        self.lock_btn.set_sensitive(False)
        self.lock_text.set_text("Waiting for the root password…")
        run_in_thread(self.root.start, self._unlocked, self._unlock_failed)

    def _unlocked(self, _):
        self.lock_btn.set_sensitive(True)
        self._refresh_lock()
        self._say("system", "Unlocked until you press Lock again or close the window.")

    def _unlock_failed(self, e):
        self.lock_btn.set_sensitive(True)
        self._refresh_lock()
        self._message("Not unlocked", str(e) if isinstance(e, RootError) else f"Unexpected error: {e}")

    # ── model ────────────────────────────────────────────────────────────────
    def _connect_model(self):
        run_in_thread(lambda: ollama.pick_model(self.host, self._wanted_model), self._model_ready, self._model_failed)

    def _model_ready(self, result):
        name, params = result
        self.budget = budget_mod.for_parameters(params)
        self.agent = Agent(self.host, name, self.budget, self.ws)
        size = f"{params / 1e9:.1f}B" if params else "size unknown"
        desc = {"small": "small model: short context, one step at a time",
                "medium": "medium model: folder tree and parts of files",
                "large": "large model: full tree, long files, several steps"}[self.budget.tier]
        self.model_label.set_text(f"Model: {name} ({size}) · {desc}")
        self._update_chat_enabled()

    def _model_failed(self, e):
        self.model_label.set_text("AI unavailable: Editor and Search still work.")
        self._update_chat_enabled()
        self._ai_error(e)

    def _update_chat_enabled(self):
        ok = self.agent is not None and not self.ws.folder_lock_reason()
        self.input.set_sensitive(ok)
        self.btn_send.set_sensitive(ok and not self.thinking)

    # ── chat ─────────────────────────────────────────────────────────────────
    def _say(self, who: str, text: str, pre: bool = False):
        buf = self.transcript.get_buffer()
        end = buf.get_end_iter()
        if buf.get_char_count():
            buf.insert(end, "\n\n")
        buf.insert_with_tags(buf.get_end_iter(), who + "\n", self._tags.get(who, self._tags["system"]))
        if pre:
            buf.insert_with_tags(buf.get_end_iter(), text, self._tags["pre"])
        else:
            buf.insert(buf.get_end_iter(), text)
        GLib.idle_add(self._scroll_down)

    def _scroll_down(self):
        adj = self.transcript_sw.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        return False

    def _greet(self):
        self.transcript.get_buffer().set_text("")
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

    def _input_key(self, _w, ev):
        if ev.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not ev.state & Gdk.ModifierType.SHIFT_MASK:
            self._send()
            return True
        return False

    def _editor_context(self) -> str:
        if not self.editor_path or not self.settings.read_contents:
            return ""
        try:
            p = self.ws.check(str(self.editor_path))
        except ActionError:
            return ""
        text = self._text(self.editor)
        limit = self.budget.max_editor_chars
        cut = text[:limit] + (f"\n[... cut at {limit} characters]" if len(text) > limit else "")
        return f"File open in the editor: {self.ws.rel(p)}\n---\n{cut}\n---"

    def _send(self):
        q = self._text(self.input).strip()
        if not q or self.agent is None or self.thinking or self.ws.folder_lock_reason():
            return
        self.input.get_buffer().set_text("")
        self._say("you", q)
        self._say("system", "SKAI is thinking…")
        self._question = q
        self.thinking = True
        self.btn_stop.set_sensitive(True)
        self._update_chat_enabled()
        editor = self._editor_context()
        agent = self.agent
        run_in_thread(lambda: agent.think(q, editor), self._plan_ready, self._plan_failed)

    def _stop(self):
        if self.agent:
            ollama.abort(self.agent.cancel)

    def _turn_over(self):
        self.thinking = False
        self.btn_stop.set_sensitive(False)
        self._update_chat_enabled()
        if self._pending_folder is not None:
            p, self._pending_folder = self._pending_folder, None
            GLib.idle_add(lambda: self.follow_folder(p) and False)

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
            self._message(AI_UNAVAILABLE_TITLE, AI_UNAVAILABLE_MESSAGE)
        elif kind == "model_missing":
            self._message("Model missing", f"The model {detail} is not installed in Ollama any more.\n"
                          "Open SKAI Manager (Alt + F9), then press New conversation.")
            self._connect_model()
        elif kind == "timeout":
            self._message("SKAI is too slow", f"The model stopped answering ({detail}).")
        elif kind == "server":
            self._message("Ollama error", f"Ollama said:\n{detail}")
        elif kind == "invalid":
            self._message("Answer not usable", f"The model's answer could not be used ({detail}).")
        else:
            log.error("unexpected error: %r", e)
            self._message("Unexpected error", f"{type(e).__name__}: {e}", Gtk.MessageType.ERROR)

    def _plan_ready(self, plan: Plan):
        self._turn_over()
        done, not_done = [], []
        for ch in plan.changes:
            try:
                ok, line = self._apply(ch)
                (done if ok else not_done).append(line)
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
        if not plan.changes and not plan.notes:
            report.append("No files were changed.")  # the model may claim otherwise: this is what happened
        if report:
            self._say("system", "\n".join(report))
        for n in plan.notes:
            self._say("system", n[:4000], pre=True)
        if not reply and not report and not plan.notes:
            self._say("SKAI", "I have nothing to add.")
        self.agent.finish(self._question, "\n".join([reply] + report))

    # ── running one change (main thread: may ask Yes/No) ─────────────────────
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
                self.editor_label.set_text(str(ch.to))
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
        if ch.overwrites:
            dirty = self.editor_path == ch.path and self.editor.get_buffer().get_modified()
            text = f"SKAI wants to replace the content of {rel}."
            if dirty:
                text += "\nYour unsaved changes in the editor will be lost."
            details = f"NOW (start):\n{ch.old_text[:1500]}\n\nNEW (start):\n{ch.content[:1500]}"
            if not self._confirm("Replace file?", text + "\nReplace it?", details):
                return False, f"change {rel}: you answered No"
        self.ws.write_file(ch.path, ch.content)
        if self.editor_path == ch.path:
            self._open_file(ch.path, force=True)
        return True, ("changed " if ch.overwrites else "created ") + rel

    # ── editor ───────────────────────────────────────────────────────────────
    def _editor_allowed(self, p: Path) -> bool:
        reason = protection_reason(p)
        if reason and not self.root.active:
            self._message("Locked", f"{p} is protected ({reason}).\nPress Unlock… first.")
            return False
        return True

    def _ask_discard(self) -> bool:
        if self.editor_path and self.editor.get_buffer().get_modified():
            return self._confirm("Unsaved changes", f"{self.editor_path.name} has unsaved changes.\nDiscard them?")
        return True

    def _editor_key(self, _w, ev):
        if ev.state & Gdk.ModifierType.CONTROL_MASK and ev.keyval in (Gdk.KEY_s, Gdk.KEY_S):
            self._save()
            return True
        return False

    def _open_file(self, p: Path, force: bool = False):
        p = resolve(p)
        if not self._editor_allowed(p):
            return
        if not force and p != self.editor_path and not self._ask_discard():
            return
        try:
            text = self.ws.read_text(p, EDITOR_LIMIT)
        except (ActionError, OSError) as e:
            self._message("Cannot open", str(e))
            return
        self.editor_path = p
        buf = self.editor.get_buffer()
        buf.set_text(text)
        buf.set_modified(False)
        rich = p.suffix.lower() in (".pdf", ".odt")
        self.editor.set_editable(not rich)
        self.editor.set_sensitive(True)
        self.editor_label.set_text(str(p) + ("  (text only, read-only)" if rich else ""))
        self.editor_label.set_tooltip_text(str(p))
        self.tabs.set_current_page(1)

    def _open_dialog(self):
        d = Gtk.FileChooserDialog(title="Open file", transient_for=self._toplevel(), action=Gtk.FileChooserAction.OPEN)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Open", Gtk.ResponseType.OK)
        d.set_current_folder(str(self.ws.folder))
        if d.run() == Gtk.ResponseType.OK and d.get_filename():
            f = d.get_filename()
            d.destroy()
            self._open_file(Path(f))
            return
        d.destroy()

    def _new_file(self):
        d = Gtk.MessageDialog(transient_for=self._toplevel(), modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.OK_CANCEL, text="New file")
        d.get_style_context().add_class("skai")
        d.format_secondary_text("Name (e.g. notes.md, list.txt). For a PDF write Markdown, then Export PDF.")
        entry = Gtk.Entry(activates_default=True)
        d.get_message_area().pack_end(entry, False, False, 0)
        d.set_default_response(Gtk.ResponseType.OK)
        entry.show()
        name = entry.get_text().strip() if d.run() == Gtk.ResponseType.OK else ""
        d.destroy()
        if not name:
            return
        p = resolve(self.ws.folder / name)
        if not self._editor_allowed(p):
            return
        if p.suffix.lower() in (".pdf", ".odt"):
            p = p.with_suffix(".md")
        if p.exists():
            self._message("Exists", f"{p.name} already exists.")
            return
        if not self._ask_discard():
            return
        try:
            self.ws.write_file(p, "")
        except (ActionError, OSError) as e:
            self._message("Not created", str(e))
            return
        self._open_file(p, force=True)

    def _save(self):
        if not self.editor_path or not self.editor.get_editable():
            return
        if not self._editor_allowed(self.editor_path):
            return
        try:
            self.ws.write_file(self.editor_path, self._text(self.editor))
        except (ActionError, OSError) as e:
            self._message("Not saved", str(e))
            return
        self.editor.get_buffer().set_modified(False)
        self.editor_label.set_text(f"{self.editor_path}  (saved)")

    def _export_pdf(self):
        if not self.editor_path or self.editor_path.suffix.lower() == ".pdf":
            return
        d = Gtk.FileChooserDialog(title="Export PDF", transient_for=self._toplevel(), action=Gtk.FileChooserAction.SAVE)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Export", Gtk.ResponseType.OK)
        d.set_do_overwrite_confirmation(True)
        d.set_current_folder(str(self.editor_path.parent))
        d.set_current_name(self.editor_path.with_suffix(".pdf").name)
        f = d.get_filename() if d.run() == Gtk.ResponseType.OK else None
        d.destroy()
        if not f:
            return
        p = resolve(f if f.lower().endswith(".pdf") else f + ".pdf")
        if not self._editor_allowed(p):
            return
        text = self._text(self.editor)
        if self.editor_path.suffix.lower() not in (".md", ".markdown", ".html", ".htm"):
            text = "\n".join("    " + line for line in text.splitlines())  # plain text stays as it is
        try:
            self.ws.write_file(p, text)
        except (ActionError, OSError) as e:
            self._message("Not exported", str(e))
            return
        self.editor_label.set_text(f"{self.editor_path}  (exported {p.name})")

    def _close_file(self, force: bool = False):
        if not force and not self._ask_discard():
            return
        self.editor_path = None
        self.editor.get_buffer().set_text("")
        self.editor.set_sensitive(False)
        self.editor_label.set_text("No file open")

    # ── search (no AI) ───────────────────────────────────────────────────────
    def _add_result(self, text: str, rel: str = ""):
        lab = Gtk.Label(label=text, xalign=0)
        lab.set_ellipsize(Pango.EllipsizeMode.END)
        lab.set_tooltip_text(text)
        row = Gtk.ListBoxRow()
        row.add(lab)
        row.rel = rel
        self.results.add(row)
        row.show_all()

    def _search(self):
        q = self.search_field.get_text().strip()
        for row in self.results.get_children():
            self.results.remove(row)
        if not q:
            return
        if self.ws.folder_lock_reason():
            self._add_result("This folder is locked: press Unlock… first.")
            return
        free = Workspace(self.ws.folder, replace(self.settings, subfolders=True, read_contents=True), self.root)
        try:
            hits = free.search(q, self.search_inside.get_active(), 500)
        except ActionError as e:
            self._add_result(str(e))
            return
        if not hits:
            self._add_result("Nothing found.")
        for h in hits:
            self._add_result(h, h.split(":", 1)[0].rstrip("/"))

    def _open_result(self, _lb, row):
        rel = getattr(row, "rel", "")
        if rel:
            p = self.ws.folder / rel
            if p.is_file():
                self._open_file(p)

    # ── end ──────────────────────────────────────────────────────────────────
    def _on_destroy(self, *_):
        if self in _panels:
            _panels.remove(self)
        if self.agent:
            ollama.abort(self.agent.cancel)
        self.root.stop()
