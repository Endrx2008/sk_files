# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The SKAI panel (GTK 3): the column on the right of every Nemo window, or a window of its own
(python3 main.py FOLDER). It looks like the rest of Nemo (system theme) and is one chat: SKAI tidies,
creates and deletes files of the folder Nemo shows (and of its subfolders, with the flag). Folder
changes show only in the header, never in the chat. SKAI may ask to open a subfolder; going back up is
for the user. The model runs in a thread; every widget, popup and file change in the GTK main thread."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import budget as budget_mod  # noqa: E402
from . import ollama  # noqa: E402
from .agent import Agent, Change, Plan  # noqa: E402
from .config import Settings, suite_host  # noqa: E402
from .fsops import ActionError, Workspace  # noqa: E402
from .guard import RootError, RootSession, protection_reason, resolve  # noqa: E402
from .theme import ACCENT, css  # noqa: E402

log = logging.getLogger(__name__)

AI_UNAVAILABLE_TITLE = "AI unavailable"
AI_UNAVAILABLE_MESSAGE = ("AI features are disabled.\n"
                          "It looks like you turned off AI in the SKAI settings.\n"
                          "Without a selected model, SKAI cannot function.")
ASK_ABOVE = 10  # moving more files than this at once asks first (deleting always asks)

_provider: Gtk.CssProvider | None = None


def install_theme():
    """A few rules only (the Skorpion orange on the title): everything else is the system theme."""
    global _provider
    if _provider is not None:
        return
    _provider = Gtk.CssProvider()
    _provider.load_from_data(css().encode("utf-8"))
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(screen, _provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


# ── background work ─────────────────────────────────────────────────────────────────────────────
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


class Panel(Gtk.Box):
    def __init__(self, folder: Path, navigate=None):
        """navigate(path): make the file manager show a subfolder (None: the panel switches by itself)."""
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        install_theme()
        self.get_style_context().add_class("skai-panel")
        self.set_border_width(6)
        self.navigate = navigate
        self.settings = Settings.load()
        self.root = RootSession()
        self.ws = Workspace(folder, self.settings, self.root)
        self.host = suite_host()
        self.agent: Agent | None = None
        self.budget = budget_mod.SMALL
        self.thinking = False
        self._pending_folder: Path | None = None
        self._continue: tuple[Path, str] | None = None  # after "Go to": the folder and the task to go on with
        self._question = ""
        self._build()
        self.set_folder(folder)
        self._greet()
        self._connect_model()
        self.connect("destroy", self._on_destroy)
        self.show_all()
        self._refresh_lock()

    # ── layout ───────────────────────────────────────────────────────────────
    def _build(self):
        head = Gtk.Box(spacing=6)
        self.title = Gtk.Label(xalign=0)
        self.title.set_ellipsize(Pango.EllipsizeMode.END)
        head.pack_start(self.title, True, True, 0)
        gear = Gtk.MenuButton()
        theme = Gtk.IconTheme.get_default()
        icon = next((n for n in ("open-menu-symbolic", "emblem-system-symbolic", "preferences-system-symbolic",
                                 "open-menu") if theme.has_icon(n)), "open-menu-symbolic")
        gear.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
        gear.set_tooltip_text("SKAI settings")
        gear.set_relief(Gtk.ReliefStyle.NONE)
        gear.set_popover(self._build_settings(gear))
        head.pack_start(gear, False, False, 0)
        self.pack_start(head, False, False, 0)

        self.path_label = Gtk.Label(xalign=0)
        self.path_label.get_style_context().add_class("dim-label")
        self.path_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.pack_start(self.path_label, False, False, 0)

        self.lock_bar = Gtk.InfoBar()
        self.lock_bar.set_no_show_all(True)  # Nemo calls show_all() on the column: we decide when it shows
        self.lock_text = Gtk.Label(xalign=0, wrap=True)
        self.lock_bar.get_content_area().add(self.lock_text)
        self.lock_btn = self.lock_bar.add_button("Unlock…", 1)
        self.lock_bar.connect("response", lambda *_: self._toggle_root())
        self.pack_start(self.lock_bar, False, False, 0)

        frame = Gtk.Frame()
        frame.set_shadow_type(Gtk.ShadowType.IN)
        self.transcript = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        for side in ("left", "right", "top", "bottom"):
            getattr(self.transcript, f"set_{side}_margin")(8)
        self.transcript.set_pixels_below_lines(2)
        buf = self.transcript.get_buffer()
        self._tags = {
            "SKAI": buf.create_tag("SKAI", weight=Pango.Weight.BOLD, foreground=ACCENT),
            "you": buf.create_tag("you", weight=Pango.Weight.BOLD),
            "info": buf.create_tag("info", style=Pango.Style.ITALIC, scale=0.92),
            "pre": buf.create_tag("pre", family="monospace", scale=0.92),
        }
        self.transcript.connect("style-updated", lambda *_: self._dim_info())
        self.transcript_sw = Gtk.ScrolledWindow()
        # AUTOMATIC, not NEVER: with NEVER the chat's minimum width grows with the column and it can no
        # longer be made narrower; the text wraps, so a horizontal bar never shows anyway
        self.transcript_sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.transcript_sw.set_min_content_width(200)
        self.transcript_sw.add(self.transcript)
        frame.add(self.transcript_sw)
        self.pack_start(frame, True, True, 0)

        # the message box: Enter makes a new line, Ctrl+Enter sends (like the other SKAI plugins)
        self.input = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False)
        for side in ("left", "right", "top", "bottom"):
            getattr(self.input, f"set_{side}_margin")(6)
        self.input.connect("key-press-event", self._input_key)
        self.input.set_tooltip_text("Enter: new line · Ctrl+Enter: send")
        in_sw = Gtk.ScrolledWindow()
        in_sw.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        in_sw.set_min_content_height(64)
        in_sw.set_max_content_height(140)
        in_sw.set_propagate_natural_height(True)
        in_sw.add(self.input)
        in_frame = Gtk.Frame()
        in_frame.set_shadow_type(Gtk.ShadowType.IN)
        in_frame.add(in_sw)
        self.pack_start(in_frame, False, False, 0)

        bottom = Gtk.Box(spacing=6)
        hint = Gtk.Label(label="Ctrl+Enter", xalign=0)
        hint.get_style_context().add_class("dim-label")
        bottom.pack_start(hint, True, True, 0)
        self.btn_send = Gtk.Button(label="Send")
        self.btn_send.set_tooltip_text("Send (Ctrl+Enter)")
        self.btn_send.get_style_context().add_class("suggested-action")
        self.btn_send.connect("clicked", lambda *_: self._stop() if self.thinking else self._send())
        bottom.pack_start(self.btn_send, False, False, 0)
        self.pack_start(bottom, False, False, 0)

    def _input_key(self, _w, ev):
        enter = ev.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
        if enter and ev.state & Gdk.ModifierType.CONTROL_MASK:
            if not self.thinking:
                self._send()
            return True
        return False  # plain Enter: a new line

    def _build_settings(self, relative_to) -> Gtk.Popover:
        pop = Gtk.Popover(relative_to=relative_to)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.set_border_width(10)
        head = Gtk.Label(xalign=0)
        head.set_markup("<b>What SKAI may do</b>")
        box.pack_start(head, False, False, 0)
        self.flag_boxes = {}
        for key, label in (
            ("subfolders", "Work in the subfolders too"),
            ("read_contents", "Read what is inside the files"),
            ("hidden_files", "See hidden files"),
            ("allow_delete", "Delete files (always asks first)"),
            ("web_search", "Search the web"),
        ):
            b = Gtk.CheckButton(label=label)
            b.set_active(bool(getattr(self.settings, key)))
            b.connect("toggled", lambda w, k=key: self._set_flag(k, w.get_active()))
            box.pack_start(b, False, False, 0)
            self.flag_boxes[key] = b
        box.pack_start(Gtk.Separator(), False, False, 4)
        self.model_label = Gtk.Label(label="Connecting to Ollama…", xalign=0, wrap=True, max_width_chars=34)
        self.model_label.get_style_context().add_class("dim-label")
        box.pack_start(self.model_label, False, False, 0)
        new = Gtk.ModelButton(text="New conversation")
        new.connect("clicked", lambda *_: self._new_conversation())
        box.pack_start(new, False, False, 0)
        box.show_all()
        pop.add(box)
        return pop

    def _dim_info(self):
        c = self.transcript.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        c.alpha = 0.6
        self._tags["info"].set_property("foreground-rgba", c)

    # ── small helpers ────────────────────────────────────────────────────────
    def _toplevel(self):
        w = self.get_toplevel()
        return w if isinstance(w, Gtk.Window) else None

    def _message(self, title: str, text: str, kind=Gtk.MessageType.WARNING):
        d = Gtk.MessageDialog(transient_for=self._toplevel(), modal=True, message_type=kind,
                              buttons=Gtk.ButtonsType.OK, text=title)
        d.format_secondary_text(text)
        d.run()
        d.destroy()

    def _confirm(self, title: str, text: str, details: str = "", details_label: str = "") -> bool:
        d = Gtk.MessageDialog(transient_for=self._toplevel(), modal=True, message_type=Gtk.MessageType.QUESTION,
                              buttons=Gtk.ButtonsType.YES_NO, text=title)
        d.format_secondary_text(text)
        d.set_default_response(Gtk.ResponseType.NO)
        if details:
            exp = Gtk.Expander(label=details_label or "Details", expanded=True)
            tv = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
            tv.get_buffer().set_text(details)
            sw = Gtk.ScrolledWindow()
            sw.set_size_request(380, 200)
            sw.add(tv)
            exp.add(sw)
            d.get_message_area().pack_end(exp, True, True, 0)
            exp.show_all()
        no = d.get_widget_for_response(Gtk.ResponseType.NO)
        if no:
            no.grab_focus()
        yes = d.run() == Gtk.ResponseType.YES
        d.destroy()
        log.info("confirm %r: %s", text, "yes" if yes else "no")
        return yes

    # ── folder, flags, lock ──────────────────────────────────────────────────
    def set_folder(self, folder: Path):
        """Shown in the header only: folder changes never go into the chat."""
        folder = resolve(folder)
        if not folder.is_dir():
            folder = folder.parent if folder.parent.is_dir() else Path.home()
        self.ws.folder = folder
        log.info("folder: %s", folder)
        self.title.set_markup(f"<span foreground='{ACCENT}' weight='bold'>SKAI</span>  "
                              f"<b>{GLib.markup_escape_text(folder.name or str(folder))}</b>")
        self.path_label.set_text(str(folder))
        self.path_label.set_tooltip_text(str(folder))
        if self.agent:
            self.agent.history.clear()  # the old folder's talk would only confuse the model
        self._refresh_lock()
        cont, self._continue = self._continue, None
        if cont and cont[0] == folder and not self.ws.folder_lock_reason():
            GLib.idle_add(lambda: self._ask(cont[1], echo=False) and False)

    def follow_folder(self, folder: Path):
        """The file manager shows another folder."""
        p = resolve(folder)
        if p == self.ws.folder:
            return
        if self.thinking:  # SKAI is answering: switch when it is done
            self._pending_folder = p
            return
        self.set_folder(p)

    def _set_flag(self, key: str, on: bool):
        setattr(self.settings, key, on)
        try:
            self.settings.save()
        except OSError as e:
            log.warning("settings not saved: %s", e)

    def _refresh_lock(self):
        reason = protection_reason(self.ws.folder)
        if self.root.active:
            self.lock_bar.set_message_type(Gtk.MessageType.INFO)
            self.lock_text.set_text("Unlocked with the root password.")
            self.lock_btn.set_label("Lock again")
            self.lock_bar.show_all()
        elif reason:
            self.lock_bar.set_message_type(Gtk.MessageType.WARNING)
            self.lock_text.set_text(f"SKAI cannot work here: {reason}.")
            self.lock_btn.set_label("Unlock…")
            self.lock_bar.show_all()
        else:
            self.lock_bar.hide()
        self._update_input()

    def _toggle_root(self):
        if self.root.active:
            self.root.stop()
            self._refresh_lock()
            return
        self.lock_btn.set_sensitive(False)
        self.lock_text.set_text("Waiting for the root password…")
        run_in_thread(self.root.start, self._unlocked, self._unlock_failed)

    def _unlocked(self, _):
        self.lock_btn.set_sensitive(True)
        self._refresh_lock()

    def _unlock_failed(self, e):
        self.lock_btn.set_sensitive(True)
        self._refresh_lock()
        self._message("Not unlocked", str(e) if isinstance(e, RootError) else f"Unexpected error: {e}")

    # ── model ────────────────────────────────────────────────────────────────
    def _connect_model(self):
        run_in_thread(lambda: ollama.pick_model(self.host), self._model_ready, self._model_failed)

    def _model_ready(self, result):
        name, params = result
        self.agent = Agent(self.host, name, budget_mod.for_parameters(params), self.ws)
        self._show_model(name, params)
        self._update_input()

    def _show_model(self, name, params):
        self.budget = budget_mod.for_parameters(params)
        size = f"{params / 1e9:.1f}B" if params else "size unknown"
        desc = {"small": "small model: short context, one step at a time",
                "medium": "medium model: folder tree and parts of files",
                "large": "large model: full tree, long files, several steps"}[self.budget.tier]
        self.model_label.set_text(f"Model: {name} ({size})\n{desc}")
        return False

    def _model_failed(self, e):
        self.model_label.set_text("AI unavailable")
        self._update_input()
        self._ai_error(e)

    def _update_input(self):
        ok = self.agent is not None and not self.ws.folder_lock_reason()
        self.input.set_sensitive(ok and not self.thinking)
        self.btn_send.set_sensitive(ok or self.thinking)
        ctx = self.btn_send.get_style_context()
        if self.thinking:
            self.btn_send.set_label("Stop")
            ctx.remove_class("suggested-action")
            ctx.add_class("destructive-action")
        else:
            self.btn_send.set_label("Send")
            ctx.remove_class("destructive-action")
            ctx.add_class("suggested-action")

    # ── chat ─────────────────────────────────────────────────────────────────
    def _say(self, who: str, text: str, style: str = ""):
        """who: "SKAI", "you" or "" (a line of information, dimmed)."""
        buf = self.transcript.get_buffer()
        if buf.get_char_count():
            buf.insert(buf.get_end_iter(), "\n\n")
        if who:
            buf.insert_with_tags(buf.get_end_iter(), who + "\n", self._tags[who])
        tag = self._tags[style] if style else (None if who else self._tags["info"])
        if tag is not None:
            buf.insert_with_tags(buf.get_end_iter(), text, tag)
        else:
            buf.insert(buf.get_end_iter(), text)
        GLib.idle_add(self._scroll_down)

    def _say_button(self, label: str, callback):
        buf = self.transcript.get_buffer()
        buf.insert(buf.get_end_iter(), "\n")
        anchor = buf.create_child_anchor(buf.get_end_iter())
        btn = Gtk.Button(label=label)
        btn.get_style_context().add_class("suggested-action")
        btn.connect("clicked", lambda b: (b.set_sensitive(False), callback()))
        self.transcript.add_child_at_anchor(btn, anchor)
        btn.show()
        GLib.idle_add(self._scroll_down)
        return btn

    def _scroll_down(self):
        adj = self.transcript_sw.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        return False

    def _greet(self):
        self.transcript.get_buffer().set_text("")
        self._say("SKAI", "Hi, I'm SKAI. Tell me what to do with the files of this folder: tidy them, "
                          "create new ones, find something or clean up.")

    def _new_conversation(self):
        if self.agent:
            self.agent.history.clear()
        self._continue = None
        self._greet()

    def _send(self):
        buf = self.input.get_buffer()
        q = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True).strip()
        if not q:
            return
        buf.set_text("")
        self._ask(q, echo=True)

    def _ask(self, q: str, echo: bool):
        if self.agent is None or self.thinking or self.ws.folder_lock_reason():
            return
        if echo:
            self._say("you", q)
            self._question = q
        self.thinking = True
        self._update_input()
        self._thinking_mark = self.transcript.get_buffer().get_char_count()
        self._say("", "SKAI is thinking…")
        agent = self.agent
        run_in_thread(lambda: self._think(agent, q), self._plan_ready, self._plan_failed)

    def _think(self, agent: Agent, q: str) -> Plan:
        """In the thread: read the SKAI Manager choice again (AI on/off, model) before every request."""
        name, params = ollama.pick_model(self.host)
        if name != agent.model:
            agent.model, agent.budget = name, budget_mod.for_parameters(params)
            GLib.idle_add(self._show_model, name, params)
        return agent.think(q)

    def _drop_thinking_line(self):
        buf = self.transcript.get_buffer()
        start = buf.get_iter_at_offset(getattr(self, "_thinking_mark", buf.get_char_count()))
        buf.delete(start, buf.get_end_iter())

    def _stop(self):
        if self.agent:
            ollama.abort(self.agent.cancel)

    def _turn_over(self):
        self.thinking = False
        self._drop_thinking_line()
        self._update_input()
        if self._pending_folder is not None:
            p, self._pending_folder = self._pending_folder, None
            GLib.idle_add(lambda: self.follow_folder(p) and False)

    def _plan_failed(self, e):
        self._turn_over()
        if getattr(e, "kind", "") == "cancelled":
            self._say("", "Stopped.")
            return
        self._ai_error(e)

    def _ai_error(self, e):
        kind = getattr(e, "kind", "")
        detail = getattr(e, "detail", str(e))
        if kind in ("disabled", "unreachable", "no_model"):
            self._message(AI_UNAVAILABLE_TITLE, AI_UNAVAILABLE_MESSAGE)
        elif kind == "model_missing":
            self._message("Model missing", f"The model {detail} is not installed in Ollama any more.\n"
                          "Open SKAI Manager (Alt + F9), then start a new conversation.")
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
        enter = None
        for ch in plan.changes:
            if ch.type == "enter":
                enter = enter or ch
                continue
            try:
                ok, line = self._apply(ch)
                (done if ok else not_done).append(line)
            except (ActionError, OSError) as e:
                not_done.append(f"{ch.type} {self.ws.rel(ch.path)}: {e}")
        not_done += [f"refused: {p}" for p in plan.problems]
        reply = plan.reply or ("Done." if done and not not_done else "")
        if reply:
            self._say("SKAI", reply)
        report = []
        if done:
            report.append("Done:\n• " + "\n• ".join(done))
        if not_done:
            report.append("Did not happen:\n• " + "\n• ".join(not_done))
        if not plan.changes and not plan.notes:
            report.append("No files were changed.")  # the model may claim otherwise: this is what happened
        if report:
            self._say("", "\n".join(report))
        for n in plan.notes:
            self._say("", n[:4000], style="pre")
        if enter is not None:
            self._offer_enter(enter.path)
        self.agent.finish(self._question, "\n".join([reply] + report))

    def _offer_enter(self, path: Path):
        rel = self.ws.rel(path)
        self._say("", f"SKAI asks to open {rel}/ to work inside it.")
        question = self._question

        def go():
            self._continue = (path, f"(The user opened {rel}/ for you: this is now the open folder.) "
                                    f"Go on with the task: {question}")
            if self.navigate:
                self.navigate(path)  # Nemo shows it; follow_folder() then continues the task
            else:
                self.follow_folder(path)
        self._say_button(f"Go to {rel}/", go)

    # ── running one change (main thread: may ask Yes/No) ─────────────────────
    def _list_for(self, files: list[Path]) -> str:
        names = [self.ws.rel(f) for f in files]
        return "\n".join(names[:2000]) + (f"\n… and {len(names) - 2000} more" if len(names) > 2000 else "")

    def _apply(self, ch: Change) -> tuple[bool, str]:
        rel = self.ws.rel(ch.path)
        if ch.type == "mkdir":
            self.ws.mkdir(ch.path)
            return True, f"made folder {rel}/"
        if ch.type == "move":
            self.ws.move(ch.path, ch.to)
            return True, f"moved {rel} → {self.ws.rel(ch.to)}"
        if ch.type == "move_many":
            dest = self.ws.rel(ch.to)
            n = len(ch.files)
            if n > ASK_ABOVE and not self._confirm(
                    "Move files?", f"SKAI wants to move {n} files into {dest}/.\nMove them?",
                    self._list_for(ch.files), f"The {n} files"):
                return False, f"move {n} files into {dest}/: you answered No"
            if not ch.to.exists():
                self.ws.mkdir(ch.to)
            moved, failed = 0, []
            for f in ch.files:
                try:
                    self.ws.move(f, ch.to / f.name)
                    moved += 1
                except (ActionError, OSError) as e:
                    failed.append(f"{self.ws.rel(f)}: {e}")
            if failed:
                raise ActionError(f"moved {moved} of {n} into {dest}/; not moved: " + "; ".join(failed[:5]))
            return True, f"moved {n} file{'s' if n != 1 else ''} into {dest}/"
        if ch.type == "delete_many":
            n = len(ch.files)
            if not self._confirm("Delete files?", f"SKAI wants to delete {n} file{'s' if n != 1 else ''}.\n"
                                 "Delete them?", self._list_for(ch.files), f"The {n} files"):
                return False, f"delete {n} files: you answered No"
            gone, failed = 0, []
            for f in ch.files:
                try:
                    self.ws.delete(f)
                    gone += 1
                except (ActionError, OSError) as e:
                    failed.append(f"{self.ws.rel(f)}: {e}")
            if failed:
                raise ActionError(f"deleted {gone} of {n}; not deleted: " + "; ".join(failed[:5]))
            return True, f"deleted {n} file{'s' if n != 1 else ''}"
        if ch.type == "delete":
            n = self.ws.count_inside(ch.path)
            what = f"the folder {rel}/ and the {n} items inside it" if ch.path.is_dir() else rel
            if not self._confirm("Delete?", f"SKAI wants to delete {what}.\nDelete it?"):
                return False, f"delete {rel}: you answered No"
            self.ws.delete(ch.path)
            return True, f"deleted {rel}"
        if ch.overwrites:
            details = f"NOW (start):\n{ch.old_text[:1500]}\n\nNEW (start):\n{ch.content[:1500]}"
            if not self._confirm("Replace file?", f"SKAI wants to replace the content of {rel}.\nReplace it?",
                                 details, "The old and the new text"):
                return False, f"change {rel}: you answered No"
        self.ws.write_file(ch.path, ch.content)
        return True, ("changed " if ch.overwrites else "created ") + rel

    # ── end ──────────────────────────────────────────────────────────────────
    def _on_destroy(self, *_):
        if self.agent:
            ollama.abort(self.agent.cancel)
        self.root.stop()
