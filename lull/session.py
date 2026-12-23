# SPDX-License-Identifier: GPL-3.0-or-later
"""Keeps a vault's session: stores it while you work, and brings it back."""

import time

from gi.repository import GLib

from lull.files import fingerprint, read
from lull.session_files import (
    Broken,
    InUse,
    SessionFiles,
    Stored,
    StoredNote,
    StoredTyped,
)

SOON = 1  # seconds after the last change
LATEST = 10  # seconds after the first one, for who never stops typing


class Session:
    """window has folder, open_notes, new_note, settings, use_settings, panel_state,
    memory and say. panel is how the last session left the panel, for once the notes
    are there."""

    def __init__(self, window):
        self._window = window
        self.panel = None
        self._files = None  # without these nothing is kept, and closing has to ask
        self._stored = None  # what open() found, for restore()
        self._news = ""
        self._timer = 0
        self._waiting_since = 0
        self._failed = False

    @property
    def active(self):
        return self._files is not None

    # --- bringing it back

    def open(self, folder):
        """Returns why this window can't have the session of a folder, or ""."""
        try:
            files = SessionFiles(folder)
        except InUse:
            return "this folder is open in another window"
        except OSError as error:
            return f"its session can't be stored, {error.strerror}"
        try:
            self._stored = files.load()
        except Broken as aside:
            self._news = f"can't read the last session, it is now in {aside}"
        except OSError as error:
            files.close()  # and don't write over it
            return f"can't read its last session, {error.strerror}"
        self._files = files
        return ""

    def let_go(self):
        """Store nothing any more, and leave it to other windows."""
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self._files:
            self._files.close()
            self._files = None

    def restore(self):
        """Open its notes again. Returns what there is to say about it, or ""."""
        window, stored = self._window, self._stored
        self._stored = None
        if not stored:
            return self._news
        window.use_settings(stored.settings)
        self.panel = stored.panel
        if stored.typed:
            window.memory.change_vault(*stored.typed)
        problems = {}  # the names of the notes that have each
        for one in stored.notes:
            problem = self._restore_note(one)
            if problem:
                name = one.path.name if one.path else "a note without a name"
                problems.setdefault(problem, []).append(name)
        return "; ".join(f"{', '.join(who)}: {what}" for what, who in problems.items())

    def _restore_note(self, one):
        """Returns what is wrong with it, if anything is."""
        problem = data = text = None
        if one.path:
            try:
                data = read(one.path)
            except OSError as error:
                problem = f"can't open it, {error.strerror}"
        if one.unsaved:
            try:
                text = self._files.text(one.id)
            except (OSError, UnicodeDecodeError):
                problem = f"its unsaved text can't be read from {self._files.place}"

        if text is None:
            if data is None:
                return problem  # the file is gone, and nothing was unsaved
            try:
                text = data.decode()
            except UnicodeDecodeError:
                return problem or "not a text file any more"
            saved = True
        else:
            saved = data == text.encode()

        note = self._window.new_note()
        note.id, note.path = one.id, one.path
        if saved:
            note.fill(text, data)
        elif data is None and not problem:
            note.fill_unsaved(text, None)
            if one.on_disk:
                problem = "the file is gone, your text is still here"
        else:
            note.fill_unsaved(text, one.on_disk)
            if not problem and fingerprint(data) != one.on_disk:
                problem = "changed on disk (:w! keeps your text, :e! takes the file)"
        if one.path and not saved:
            note.seen = fingerprint(data)  # what there is to say about it is said here
        if one.mode != "live":
            note.set_mode(one.mode)
        note.show_offset(one.cursor)
        return problem

    # --- storing it

    def touch(self):
        """Something changed, so store it soon."""
        if not self._files:
            return
        now = time.monotonic()
        if not self._timer:
            self._waiting_since = now
        elif now - self._waiting_since > LATEST:
            return  # let it happen now
        else:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(SOON * 1000, self._on_time)

    def _on_time(self):
        self._timer = 0
        try:
            self._store()
            self._failed = False
        except OSError as error:
            if not self._failed:  # once is enough
                self._window.say(f"the session can't be stored: {error.strerror}")
            self._failed = True
        return GLib.SOURCE_REMOVE

    def _store(self, dropped=()):
        notes, texts = [], {}
        for note in self._window.open_notes:
            if note.blank or (note in dropped and not note.path):
                continue
            unsaved = note not in dropped and (note.modified or not note.path)
            if unsaved:
                texts[note.id] = note.text
            notes.append(
                StoredNote(
                    id=note.id,
                    path=note.path,
                    cursor=note.cursor_offset,
                    mode=note.preview.mode,
                    on_disk=note.on_disk,
                    unsaved=unsaved,
                )
            )
        window = self._window
        memory = window.memory
        typed = StoredTyped(list(memory.commands), list(memory.searches))
        stored = Stored(notes, window.settings, window.panel_state, typed)
        self._files.store(stored, texts)

    def finish(self, dropped=()):
        """Before the window closes. Unsaved changes in dropped are not kept. Returns
        False if nothing could be kept."""
        if not self._files:
            return False
        try:
            self._store(dropped)
        except OSError:
            return False
        self.let_go()
        return True
