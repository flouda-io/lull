# SPDX-License-Identifier: GPL-3.0-or-later
"""The window: which notes are open, their files and links. bin/lull starts it."""

import argparse
import os
import re
from functools import partial
from pathlib import Path
from urllib.parse import unquote

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from lull.bottom_line import BottomLine
from lull.broken_links import name_links
from lull.colors import read_looks
from lull.commands import note_commands
from lull.completions import complete
from lull.disk_watch import DiskWatch
from lull.edited import EditedNotes
from lull.explorer import Explorer
from lull.files import as_text, fingerprint, note_path, read, short, write
from lull.history import History, Place
from lull.history_tab import HistoryTab
from lull.image_moves import ImageMoves, correct, goes
from lull.image_paste import ImagePaste
from lull.links import LinkSuggestions, linked_path
from lull.note import Note
from lull.note_view import MARGIN
from lull.open_notes import OpenNotes
from lull.panel import Panel
from lull.profile import DEFAULT, Profile, usable_name
from lull.recent import Recent
from lull.saving import NotSaved, keep, save
from lull.search_tab import SearchTab
from lull.session import Session
from lull.session_files import StoredPanel
from lull.suggestions import SuggestionList
from lull.text_changes import find_changes
from lull.undo import Undo
from lull.unfinished import recover
from lull.versions import EMPTY, Damaged, Versions
from lull.vim_memory import VimMemory
from lull.zoom import KEYS as ZOOM_KEYS
from lull.zoom import Zoom

APP_ID = "net.flouda.Lull"

# Sizes and spacing only. Every color comes from the user's theme.
CSS = """
.status { margin: 6px 12px; }
.side { border-left: 1px solid alpha(currentColor, 0.1); }
.tabs image { -gtk-icon-size: 1.2em; padding: 4px 2px; }
/* note_view.py draws it instead. */
.note text selection, .explorer text selection { background: transparent; color: transparent; }
.suggestions {
  padding: 4px;
  border: 1px solid alpha(currentColor, 0.1);
  border-radius: 10px;
  background: @popover_bg_color;
  color: @popover_fg_color;
  box-shadow: 0 2px 8px @popover_shade_color;
}
label.suggestions { padding: 8px 12px; }
.suggestions > box { padding: 3px 10px; border-radius: 6px; }
.suggestions .chosen { background: alpha(currentColor, 0.12); }
"""
TEXT_SIZE = 1.15  # compared to the desktop's normal text
LINE_LENGTH = 120  # in characters, roughly, since letters differ in width
LETTER_WIDTH = 7.9  # the average in pixels, at the normal text size
VIEWING_MODES = ("live", "read-only", "source")
# With Ctrl, back to the previous note. ^ can be a dead key, and is on the 6 for many.
PREVIOUS_NOTE = (Gdk.KEY_asciicircum, Gdk.KEY_dead_circumflex, Gdk.KEY_6)


class Window(Adw.ApplicationWindow):
    def __init__(self, app, profile, folder, path=None):
        """path can be a note that does not exist yet, or None for a nameless one."""
        super().__init__(application=app)
        self.set_default_size(900, 900)
        self.folder = folder  # the vault, and where names typed after :e and :w start
        self.note = None  # the one in sight
        self._peek = None  # shows other versions of it, see peek()
        self.open_notes = []  # the one used last comes first
        self.edited = EditedNotes()
        self._history = History()
        self._undo = Undo(self)
        self._profile = profile
        self._session = Session(self, profile)
        self._disk = DiskWatch(self)
        self._message = ""
        self._leaving = False  # is it decided that the window closes?
        self.line_length = LINE_LENGTH
        self._hide_marks = True
        self._zoom = Zoom("note", TEXT_SIZE)

        self._bottom_line = BottomLine(on_mode_click=self._next_mode)
        self._stack = Gtk.Stack(hhomogeneous=False, vhomogeneous=False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        # As much room above the note as the bottom line takes below it. An empty line
        # with the same looks also follows the font.
        above = Gtk.Label(label=" ")
        above.add_css_class("status")
        box.append(above)
        # The panel has its own overlay, below the one for suggestions.
        note_area = Gtk.Overlay(child=self._stack)
        self._overlay = Gtk.Overlay(child=note_area, vexpand=True)
        box.append(self._overlay)
        box.append(self._bottom_line.widget)
        self.set_content(box)

        self._looks = looks = read_looks(self)
        self._bottom_line.set_caret_color(looks.colors["accent"])
        self._link_list = SuggestionList(self._overlay)
        self._links = LinkSuggestions(self)
        command_list = SuggestionList(self._overlay, at_bottom=True)
        self._panel = Panel()
        self._files = Explorer(self, folder, looks, command_list)
        self._open_tab = OpenNotes(self, looks, command_list)
        self._recent_tab = Recent(self, looks, command_list)
        self._history_tab = HistoryTab(self, looks, command_list)
        self.memory = VimMemory(lambda: self._session.touch())  # for all notes
        self._search_tab = SearchTab(self, looks, command_list, self.memory)
        self._panel.add(self._files)
        self._panel.add(self._open_tab)
        self._panel.add(self._search_tab)
        self._panel.add(self._recent_tab)
        self._panel.add(self._history_tab)
        note_area.add_overlay(self._panel.widget)
        # Opening a folder or searching changes the text of the list.
        for tab in (self._files, self._search_tab):
            listed = tab.view.get_buffer()
            listed.connect("changed", lambda _: self._session.touch())
        self._vim_options = {
            "commands": note_commands(self),
            "on_status": self.show_status,
            "follow": self._follow_link,
            "back": self._go_back,
            "forward": self._go_forward,
            "refuse": self.refuse_edit,
            "suggestion_list": command_list,
            "complete": lambda typed: complete(typed, self.folder, profile.vaults),
            "mappings": {"\\": self._panel.show, "-": self.show_files},
            "memory": self.memory,
            "older": self._undo.older,
            "newer": self._undo.newer,
            "paste_image": ImagePaste(self).start,
        }

        self._normal_settings = self.settings
        problem = self._session.open(folder)
        news = self._begin(path)
        if problem:
            problem = f"notes without a name are not kept here: {problem}"
            news = "; ".join(filter(None, (problem, news)))
        if news:
            self.say(news)
        elif profile.is_new and profile.name != DEFAULT:
            self.say(f"new profile: {profile.name}")
        self.connect("notify::focus-widget", self._on_focus)
        self.connect("realize", self._on_realize)
        self.connect("notify::is-active", self._on_active)

        # On the window, so it runs before the key reaches vim in the text.
        keys = Gtk.EventControllerKey.new()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._before_key)
        self.add_controller(keys)
        self.connect("close-request", self._on_close)

    # --- keys

    def _before_key(self, _controller, keyval, _keycode, state):
        self.note.preview.flush()
        if self._message:
            self.say("")
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if state & Gdk.ModifierType.CONTROL_MASK and self._window_key(keyval, shift):
            return True
        if self._in_panel:
            tab = self._panel.tab
            back = keyval == Gdk.KEY_ISO_Left_Tab
            if (back or keyval == Gdk.KEY_Tab) and tab.ready:
                self._panel.step(-1 if back or shift else 1)
                return True
            return tab.handle_key(keyval, state)
        if self.note.suggestions.handle_key(keyval, state):
            return True
        return self.note.vim.handle_key(keyval, state)

    def _window_key(self, keyval, shift):
        """The keys with Ctrl that work in the note and in the panel. Most of them only
        while vim has no other use for them."""
        if keyval in ZOOM_KEYS:
            self._change_zoom(ZOOM_KEYS[keyval])
            return True
        if not self._active.ready:
            return False
        if shift and keyval in (Gdk.KEY_H, Gdk.KEY_h):
            self._panel.show(self._history_tab)
        elif keyval == Gdk.KEY_h:
            self._focus_note()
        elif keyval == Gdk.KEY_l:
            if self._panel.visible:
                self._panel.show()
        elif keyval == Gdk.KEY_backslash:
            self._panel.show(self._open_tab)
        elif keyval in (Gdk.KEY_slash, Gdk.KEY_KP_Divide):
            self._panel.show(self._search_tab)
            self._search_tab.begin()
        elif shift and keyval in (Gdk.KEY_R, Gdk.KEY_r):
            self._panel.show(self._recent_tab)
        elif keyval in PREVIOUS_NOTE:
            self._go_to_previous()
        else:
            return False
        return True

    # --- sizes

    def _change_zoom(self, step):
        zoom = self._panel.zoom if self._in_panel else self._zoom
        zoom.change(step)
        self._set_widths()
        self.say(f"text size {round(zoom.factor * 100)}%")

    def set_line_length(self, letters):
        self.line_length = letters
        self._set_widths()

    def _set_widths(self):
        # The column grows with the text, so lines keep about the same words.
        letters = self.line_length * LETTER_WIDTH * self._zoom.factor
        shown = [*self.open_notes, self._peek] if self._peek else self.open_notes
        for note in shown:
            note.set_width(round(letters) + 2 * MARGIN)
        self._session.touch()

    @property
    def settings(self):
        """What the session keeps besides the notes."""
        return {
            "line_length": self.line_length,
            "hide_marks": self._hide_marks,
            "text_size": self._zoom.steps,
            "panel_text_size": self._panel.zoom.steps,
            "panel_width": self._panel.width,
        }

    def use_settings(self, settings):
        """Before any note is open. One that is missing stays as it is."""
        now = {**self.settings, **settings}
        self.line_length = now["line_length"]
        self._hide_marks = bool(now["hide_marks"])
        self._zoom.steps = now["text_size"]
        self._panel.zoom.steps = now["panel_text_size"]
        self._panel.width = now["panel_width"]

    # --- the bottom line

    def say(self, message):
        self._message = message
        self.show_status()

    def show_status(self):
        if not self.note:
            return  # the window is still being built
        if self._message:
            self._bottom_line.show(self._message, "", typing=False)
        else:
            active = self._active
            self._bottom_line.show(*active.status, active.typing, active.after_caret)
        self._disk.try_again()

    def refuse_edit(self):
        self.say("read-only (:live to edit)")

    def _show_path(self):
        path = self.note.path
        self.set_title(path.name if path else "new note")
        if path and self.folder in path.parents:
            path = path.relative_to(self.folder)
        self._bottom_line.show_path(str(path or "new note"))
        self._disk.follow_notes()  # every change of notes or names comes by here
        self.note.preview.check_images()

    def _on_modified(self, note):
        if note is self.note:
            self._bottom_line.show_unsaved(note.modified)
        self._panel.tab.view.queue_draw()  # it has dots too
        self._follow_history()
        self._session.touch()

    def _on_edited(self, note):
        if self.edited.add(note):
            self._panel.refresh()
        self._follow_history()
        self._session.touch()

    def _follow_history(self):
        if self._panel.visible and self._panel.tab is self._history_tab:
            self._history_tab.refresh_soon()

    def forget_edited(self, entries):
        """Take them off the Recent tab, until they are edited again."""
        self.edited.remove(entries)
        self._panel.refresh()
        self._session.touch()

    # --- the panel

    @property
    def _in_panel(self):
        return self.get_focus() is self._panel.tab.view

    @property
    def _active(self):
        """What the keyboard is in: a tab of the panel, or the note's vim."""
        return self._panel.tab if self._in_panel else self.note.vim

    @property
    def ready(self):
        """Is nothing being typed, asked or half done?"""
        return self._active.ready and self.note.vim.ready

    def _on_realize(self, _window):
        def on_width(*_):
            GLib.idle_add(self._panel.fit)  # once everything has its new size

        self.get_surface().connect("notify::width", on_width)

    def _on_active(self, *_):
        if self.is_active():
            self._disk.check()  # in case watching the files missed something
            self.note.preview.check_images()

    def _on_focus(self, *_):
        self.note.view.queue_draw()  # only the active side shows its current line
        self.note.preview.set_in_use(not self._in_panel)
        tab = self._history_tab
        tab.set_in_use(self._in_panel and self._panel.tab is tab)
        self._panel.tab.view.queue_draw()
        self.show_status()
        self._session.touch()  # the panel may have opened or closed

    def _focus_note(self):
        self.peek(None)  # or the keyboard would go to something that is not in sight
        self.note.view.grab_focus()

    def show_files(self):
        """Open the panel at the Files tab, or go there."""
        self._panel.show(self._files)

    def close_panel(self):
        self._focus_note()
        self._panel.hide()

    @property
    def panel_state(self):
        """What the session keeps of it."""
        panel = self._panel
        return StoredPanel(
            panel.visible, panel.tab.name, self._files.left, self._search_tab.left
        )

    def _restore_panel(self, state):
        """The keyboard starts in the note, also if it was in the panel."""
        self._files.left = state.files
        self._search_tab.left = state.search
        self._panel.choose(state.tab)
        if state.visible:
            self._panel.show()
            self._focus_note()

    def files_moved(self, changes):
        """Keep up with notes that got another name or place. Returns what went wrong,
        or ""."""
        problem = self._session.files_moved(changes)
        relocate = changes.relocate
        self._history.relocate(relocate)
        self.edited.relocate(relocate)
        for note in self.open_notes:
            if note.path:
                if goes(note.path, changes):
                    note.forget_versions()
                note.path = relocate(note.path)
                if not note.path.exists():
                    note.seen = None  # deleted in the file list, so that is no news
        self._show_path()
        self._session.touch()
        return problem

    def correct_addresses(self, fixes):
        """Notes or what they link to went somewhere else. fixes has the new addresses of
        each note's links and images. Returns what went wrong, or ""."""
        missed = []
        problems = {}  # with the history, each once and in this order
        for path, addresses in fixes.items():
            note = self.find_note(path)
            try:
                data = read(path)
                # Unsaved text in another session or window would not fit the file any
                # more, and neither would text of a file that just changed.
                unsaved = not note and self._session.has_unsaved(path)
                changed = note and fingerprint(data) != note.on_disk
                if data is None or unsaved or changed:
                    missed.append(path.name)
                    continue
                new = correct(data.decode(), addresses).encode()
                if new != data and not os.access(path, os.W_OK):
                    missed.append(path.name)  # replacing it would work all the same
                    continue
                if new != data:
                    when = path.stat().st_mtime
                    problem = self.keep_version(path, data, when, original=True)
                    write(path, new)
                    problem = self.keep_version(path, new) or problem
                    if problem:
                        problems[f"{path.name}: {problem}"] = True
                if note:
                    note.follow_file(partial(correct, addresses=addresses), new)
            except (OSError, UnicodeDecodeError):
                missed.append(path.name)
        if missed:
            problems[f"links not corrected in {', '.join(missed)}"] = True
        return "; ".join(problems)

    def files_added(self):
        """Lull made a new file, which may be in sight in the panel."""
        self._panel.refresh()

    # --- the vault

    def _begin(self, path=None):
        """Bring back the session, and open a note if there is a path. Returns what
        there is to say about it, or ""."""
        # First, because the session may have notes that it puts back.
        recovered = recover(self.folder)
        news = "; ".join(filter(None, (recovered, self._session.restore())))
        self._show(self.open_notes[0] if self.open_notes else self.new_note())
        if path:
            self.open_note(path, start=True)
        if self._session.panel:
            self._restore_panel(self._session.panel)
        return news

    def go_to_vault(self, name=""):
        """:vault goes on in another folder. Without a name, it says which one this is."""
        if not name:
            profile = self._profile.name
            where = f" (profile {profile})" if profile != DEFAULT else ""
            self.say(short(self.folder) + where)
            return
        try:
            folder = (self.folder / Path(name).expanduser()).resolve()
        except RuntimeError:  # no such ~user
            folder = None
        if not folder or not folder.is_dir():
            self.say(f"no such folder: {name}")
        elif folder == self.folder:
            self.say(f"already here: {short(folder)}")
        else:
            # Later, because vim is still busy running this command.
            GLib.idle_add(self._switch_vault, folder)

    def _switch_vault(self, folder):
        session = Session(self, self._profile)
        problem = session.open(folder)
        if problem:
            self.say(f"not switched to {short(folder)}: {problem}")
            return
        if not self._may_close(switching=True):
            session.let_go()
            return
        self._session.let_go()  # or it could store the new notes as its own
        self.close_panel()
        old, self.open_notes = self.open_notes, []
        self.folder, self._session = folder, session
        self.edited = EditedNotes()
        self._history = History()
        self._files.change_root(folder)
        self._search_tab.clear()
        self._panel.choose(self._files.name)
        self.use_settings(self._normal_settings)
        self.memory.change_vault()
        news = self._begin()
        for note in old:
            self._stack.remove(note.widget)
        self.say(news or short(folder))

    # --- the open notes

    @property
    def note_path(self):
        return self.note.path

    def new_note(self):
        note = self._make_note(self._on_modified, self._on_edited)
        self._undo.watch(note)
        self.open_notes.append(note)
        self._set_widths()
        return note

    def _make_note(self, on_modified, on_edited):
        note = Note(
            self._looks,
            on_modified,
            on_edited,
            self._overlay,
            self._link_list,
            self._links,
            self._vim_options,
        )
        self._zoom.add(note.view)
        if not self._hide_marks:
            note.preview.set_hide_marks(False)
        self._stack.add_child(note.widget)
        return note

    def peek(self, text):
        """Show an earlier version in the place of the note, which stays as it is. None
        shows the note again."""
        note = self.note
        if text is None:
            self._stack.set_visible_child(note.widget)
            return
        if not self._peek:
            self._peek = self._make_note(lambda _: None, lambda _: None)
            self._peek.view.set_focusable(False)  # it is only there to look at
            self._set_widths()
        peek = self._peek
        mode = "source" if note.preview.mode == "source" else "read-only"
        if peek.preview.mode != mode:
            peek.set_mode(mode)
        if peek.preview.hide_marks != self._hide_marks:
            peek.preview.set_hide_marks(self._hide_marks)
        peek.path = note.path  # for its images
        peek.preview.check_images()
        peek.fill(text, None)
        self._stack.set_visible_child(peek.widget)
        changes = find_changes(note.text, text)
        peek.show_offset(changes[0][0] if changes else note.cursor_offset)

    def note_history(self):
        """The Versions of the note in sight, and their Tree."""
        path = self.note.path
        if not path:
            return None, EMPTY
        versions = Versions(self._profile.note(path))
        try:
            tree = versions.load()
            data = read(path) if tree.versions else None
            contents = {one.number: one.content for one in tree.versions}
            if data is not None and fingerprint(data) != contents[tree.current]:
                # Another program changed it while it was not open here.
                self.keep_version(path, data, path.stat().st_mtime)
                tree = versions.load()
            return versions, tree
        except Damaged as aside:
            self.say(f"the history was damaged, and is now in {aside}")
        except OSError as error:
            self.say(f"can't read the history: {error.strerror}")
        return versions, EMPTY

    def find_note(self, path):
        """The open note with this path. A link to its file is a note of its own."""
        for note in self.open_notes:
            if note.path and note.path == path:
                return note
        return None

    def _show(self, note):
        """Bring a note into sight. The keyboard stays in the panel if it is there."""
        left, in_panel = self.note, self._in_panel
        if note is left:
            return
        if left:
            left.leave()
        self.note = note
        self.open_notes.remove(note)
        self.open_notes.insert(0, note)
        self._stack.set_visible_child(note.widget)
        (self._panel.tab if in_panel else note).view.grab_focus()
        note.preview.set_in_use(not in_panel)
        if left in self.open_notes and left.blank:
            self._forget(left)  # nothing was written there
        self._show_path()
        self._bottom_line.show_unsaved(note.modified)
        self._bottom_line.show_mode(note.preview.mode)
        self._panel.refresh()
        self.show_status()
        self._session.touch()

    def go_to_note(self, note):
        """The same, and Ctrl+O comes back."""
        if note is not self.note:
            here = self._here()
            self._show(note)
            self._remember(here)

    def bring_up(self, note_id, path):
        """A note from the Search tab, which may be closed by now. Returns False if that
        fails."""
        found = [note for note in self.open_notes if note.id == note_id]
        if found:
            self.go_to_note(found[0])
        elif path:
            return self.open_note(path)
        else:
            self.say("this note is closed")
        return bool(found)

    def show_match(self, note_id, path, offset):
        """The same, and go to a match in it. The text may have changed since, so go to
        the one that is closest to where it was."""
        came_from, here = self.note, self._here()
        if not self.bring_up(note_id, path):
            return
        if self.note is came_from:
            self.note.leave()  # visual mode
            self._remember(here)
        self._focus_note()
        matches = self.note.vim.show_matches()
        if not matches:
            self.say("this is not in the note any more")
            return
        starts = [start for start, _ in matches]
        self.note.show_offset(min(starts, key=lambda start: abs(start - offset)))

    def _go_to_previous(self):
        if len(self.open_notes) > 1:
            self.go_to_note(self.open_notes[1])
        else:
            self.say("no other note is open")

    def open_note(self, path, start=False):
        """Go to a note, and open it if it isn't yet. start one that doesn't exist.
        Returns False, and changes nothing, if that fails."""
        note = self.find_note(path)
        news = ""
        if not note:
            if not start and not path.is_file():
                broken = path.is_symlink()
                why = "a link to a file that is not there" if broken else "no such note"
                self.say(f"{why}: {path.name}")
                return False
            note, news = self._bring(path, start)
            if not note:
                self.say(news)
                return False
        self.go_to_note(note)
        if news:
            self.say(news)
        elif note.on_disk is None and not note.modified:
            self.say(f"new note: {path.name}")
        return True

    def _bring(self, path, start=False):
        """Open a note, but don't show it yet. Returns it, or None if that fails, and
        what there is to say about it, or ""."""
        note, problem = self._session.open_note(path, start)
        if not problem and note and note.modified:
            problem = "your unsaved text is back"
        return note, f"{path.name}: {problem}" if problem else ""

    def _read(self, path):
        """Its text and exact content, or None if that fails."""
        try:
            data = read(path)
            return as_text(data or b""), data
        except OSError as error:
            self.say(f"can't open {path.name}: {error.strerror}")
        except UnicodeDecodeError:
            self.say(f"can't open {path.name}: not a text file")
        return None

    def start_note(self, name=""):
        """:new starts an empty note, which gets its name when it is saved. With a name
        it is the same as :e."""
        if name:
            self.edit(name)
        elif not self.note.blank:
            self.go_to_note(self.new_note())
        self._focus_note()  # to write there, also when this is from the panel

    def edit(self, name="", force=False):
        """:e opens a note by name. Without one, it reads this note again."""
        note = self.note
        path = note_path(self.folder, name) if name else note.path
        if path is None:
            self.say("open what? :e name")
        elif self.find_note(path) is not note:
            self.open_note(path, start=True)
        else:
            found = self._read(note.path)
            if not found:
                return
            if found[1] is None:  # the text here may be all that is left of it
                self.say("there is no file to read, your text stays (:w creates it)")
            elif note.modified and not force:
                self.say("unsaved changes: :w first, or :e! to drop them")
            else:
                note.fill(*found)

    def close_note(self, note=None, force=False):
        """The one used before it comes into sight."""
        note = note or self.note
        if note.modified and not note.blank and not force:
            save = ":wq" if note.path else ":wq name"
            self.say(f"unsaved changes: {save} to save them, :q! to drop them")
            return
        if note is self.note:
            others = [one for one in self.open_notes if one is not note]
            self.go_to_note(others[0] if others else self.new_note())
        if note in self.open_notes:
            self._forget(note)
        self._panel.refresh()

    def _forget(self, note):
        self.open_notes.remove(note)
        self._stack.remove(note.widget)
        self._history.forget(note)
        self.edited.forget(note)
        self._disk.follow_notes()
        self._session.touch()

    # --- links

    def _follow_link(self):
        """Returns False if there is no link here, so the key keeps its meaning."""
        link = self.note.preview.link_at_cursor()
        if link is None:
            return False
        target = link.target
        if re.match(r"(https?://|mailto:)", target, re.IGNORECASE):
            Gtk.UriLauncher.new(target).launch(self, None, self._on_launched)
            return True
        if re.match(r"[a-z][a-z0-9+.-]*:", target, re.IGNORECASE):
            self.say(f"not opened: {target}")
            return True

        name, _, anchor = target.partition("#")
        came_from, here = self.note, self._here()
        if name and not self.open_note(linked_path(self.note, name, self.folder)):
            return True
        if self.note is came_from:
            self._remember(here)
        if anchor:
            # In another note, no heading comes before the link.
            after = here.offset if self.note is came_from else 0
            anchor = unquote(anchor)
            offset = self.note.preview.find_heading(anchor, link.text, after)
            if offset is None:
                self.say(f"no heading for {link.text or anchor}")
            else:
                self.note.show_offset(offset)
        return True

    def _on_launched(self, launcher, result):
        try:
            launcher.launch_finish(result)
        except GLib.Error as error:
            # Closing the question which app to use is no problem.
            if not error.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED):
                self.say(f"can't open {launcher.get_uri()}: {error.message}")

    def _here(self):
        return Place(self.note.id, self.note.path, self.note.cursor_offset)

    def _remember(self, place):
        """For Ctrl+O. A blank note is gone once another one is in sight."""
        if place.path or any(note.id == place.note for note in self.open_notes):
            self._history.remember(place)

    def _go_back(self):
        return self._travel(self._history.back, self._history.forward)

    def _go_forward(self):
        return self._travel(self._history.forward, self._history.back)

    def _travel(self, places, way_back):
        if not places:
            return False
        place, here = places.pop(), self._here()
        open_ones = [note for note in self.open_notes if note.id == place.note]
        note = open_ones[0] if open_ones else self.find_note(place.path)
        news = ""
        if not note:
            if not place.path.is_file():
                self.say(f"no such note: {place.path.name}")
                return True
            note, news = self._bring(place.path)
            if not note:
                self.say(news or f"no such note: {place.path.name}")
                return True
        way_back.append(here)
        self._show(note)
        note.show_offset(place.offset)
        if news:
            self.say(news)
        return True

    # --- how the note looks

    @property
    def note_view(self):
        return self.note.view

    def set_mode(self, mode):
        self.note.set_mode(mode)
        self._bottom_line.show_mode(mode)
        self._session.touch()

    def set_hide_marks(self, hide):
        self._hide_marks = hide
        for note in self.open_notes:
            note.preview.set_hide_marks(hide)
        self._session.touch()

    def _next_mode(self):
        """A click on the viewing mode. The keyboard stays where it is."""
        if self.note.vim.inserting:
            self.note.vim.cancel()  # there may be nothing to insert into any more
        place = VIEWING_MODES.index(self.note.preview.mode) + 1
        self.set_mode(VIEWING_MODES[place % len(VIEWING_MODES)])

    # --- saving and closing

    def save_note(self, name="", force=False, note=None):
        """:w, or :w name. That names a new note, or saves a copy of another one."""
        note = note or self.note
        path = note_path(self.folder, name) if name else note.path
        if path is None:
            self.say("this note has no name yet: :w name")
            return False
        same = self.find_note(path)
        if same is note:
            path = note.path
        elif same:
            self.say(f"not saved: {path.name} is open too")
            return False
        known = note.on_disk if path == note.path else None
        text, images = note.text, None
        if note.path is None:
            others = [other.text for other in self.open_notes if other is not note]
            images = ImageMoves(text, self.folder, path.parent, others)
            text = name_links(images.text, self.folder, path, images.moves)
        data = text.encode()
        versions = Versions(self._profile.note(path))
        # A copy under another name has nothing to do with these.
        mine = note.path in (None, path)
        base, asides = (note.base, note.asides) if mine else (None, [])
        try:
            problem, asides = save(
                path, data, versions, known, force, base, asides, images
            )
        except NotSaved as why:
            self.say(f"not saved: {why}")
            return False
        history = problem and f", but {problem}"
        if note.path not in (None, path):
            self._panel.refresh()
            self.say(f"copy saved: {path.name}{history}")
            return True
        named = note.path is None
        if named:
            self.edited.forget(note)  # it goes by its path from now on
        note.path = path
        if named:
            self._history.rename(note)
        if named or note.modified:
            self.edited.add(note)  # maybe it was changed in an earlier session
        note.base, note.asides = None, asides
        if text == note.text:
            note.saved(data)
        else:
            note.take(text, data)  # its links and images have other paths now
        self._show_path()
        self._panel.refresh()
        self.say((f"saved: {path.name}" if name else "saved") + history)
        return True

    def keep_version(self, path, data, when=None, original=False, base=None):
        """For the history of a note, see saving.keep()."""
        versions = Versions(self._profile.note(path))
        return keep(versions, data, when, original, base)

    def clear_history(self, sure=False):
        """:clear-history asks for the ! that deletes the versions of this note."""
        path = self.note.path
        if not path:
            self.say("a note without a name has no history")
            return
        versions = Versions(self._profile.note(path))
        try:
            count = len(versions.load().versions)
            if sure:
                versions.clear()
                self.note.forget_versions()
        except Damaged as aside:
            self.say(
                f"it was damaged, and is now in {aside} (:clear-history! deletes it)"
            )
            return
        except OSError as error:
            self.say(f"can't clear the history: {error.strerror}")
            return
        what = f"{count} version{'s' if count != 1 else ''}"
        if sure:
            self.say(f"history cleared: {what}")
        elif count:
            self.say(f"this deletes {what} of {path.name} for good: :clear-history!")
        else:
            self.say("this note has no history yet")

    def save_all(self):
        """:wa. Stops at a note that can't be saved, and shows it. Notes without a name
        are left to the session, if there is one."""
        kept = self._session.active
        unsaved = [n for n in self.open_notes if n.modified and (n.path or not kept)]
        problems = []
        for note in unsaved:
            if not self.save_note(note=note):
                why = self._message
                self.go_to_note(note)
                self.say(why)
                return False
            if self._message != "saved":
                problems.append(f"{note.path.name} {self._message}")
        if problems:
            self.say("; ".join(problems))
            return True
        self.say(f"saved: {len(unsaved)} notes" if len(unsaved) != 1 else "saved")
        return True

    def quit_note(self, force=False):
        """:q closes this note, and :q! drops its changes. When only an empty one is
        left, there is nothing to close but Lull."""
        if self.note.blank and len(self.open_notes) == 1:
            self.quit()
        else:
            self.close_note(force=force)

    def quit(self):
        """:qa. The session keeps the unsaved changes."""
        if self._may_close():
            self._leave()

    def quit_anyway(self):
        """:qa! drops all changes."""
        self._session.finish(dropped=self.open_notes)
        self._leave()

    def _leave(self):
        self._leaving = True
        # Later, because vim is still busy running this command.
        GLib.idle_add(self.close)

    def _on_close(self, _window):
        return not self._leaving and not self._may_close()

    def _may_close(self, switching=False):
        """If there are changes that would get lost, show them and say so. Normally the
        session keeps them all, except changes to the file list. switching is for when
        only the vault closes."""
        if self._files.has_changes:
            self._panel.show(self._files)
            self.say("unsaved changes here: :w to apply them, :e! to drop them")
            return False
        notes = self._session.finish()
        if notes:
            if self.note not in notes:
                self.go_to_note(notes[0])
            self._focus_note()
            drop_all = ":q! in each" if switching else ":qa!"
            save = ":w to save" if self.note.path else ":w name to save"
            if len(notes) > 1:
                count = f"{len(notes)} notes have unsaved changes"
                self.say(f"{count}: :wa to save them, {drop_all} to drop them")
            else:
                self.say(f"unsaved changes: {save}, :q! to drop them")
        return not notes


def main():
    parser = argparse.ArgumentParser(prog="lull", description="A calm markdown editor.")
    parser.add_argument(
        "path",
        nargs="?",
        help="a note, or a folder to go on in (default: this folder)",
    )
    parser.add_argument(
        "--last",
        action="store_true",
        help="go on in the folder that was opened last, or in your home folder. With a "
        "note: in the outermost folder around it that was opened before",
    )
    parser.add_argument(
        "--profile",
        metavar="name",
        default=DEFAULT,
        help="keep sessions and unsaved text apart from those of other profiles",
    )
    args = parser.parse_args()
    if not usable_name(args.profile):
        parser.error("a profile is named with letters, numbers, dots, - and _")
    profile = Profile(args.profile)
    if args.last and not args.path:
        path = profile.last_vault() or Path.home()
    else:
        path = note_path(Path.cwd(), args.path or ".")
    folder, note = (path, None) if path.is_dir() else (path.parent, path)
    if not folder.is_dir():
        parser.error(f"no such folder: {folder}")
    # A vault is always the real folder. A note in it can be a link.
    folder = folder.resolve()
    if note:
        note = folder / note.name
        if args.last:
            folder = profile.vault_around(folder)

    # Every window is its own process for now, so one can't take down the others.
    flags = Gio.ApplicationFlags.NON_UNIQUE
    app = Adw.Application(application_id=APP_ID, flags=flags)

    def activate(app):
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        Window(app, profile, folder, note).present()

    app.connect("activate", activate)
    return app.run([])
