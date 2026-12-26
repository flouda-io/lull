# SPDX-License-Identifier: GPL-3.0-or-later
"""Keeps a vault's session, and the unsaved text of every note: stores them while you
work, and brings them back."""

import time

from gi.repository import GLib

from lull.files import as_text, fingerprint, read, short
from lull.image_moves import goes
from lull.session_files import (
    Broken,
    InUse,
    NoteFiles,
    Stored,
    StoredNote,
    StoredTyped,
    Unsaved,
    VaultFiles,
)
from lull.versions import Versions

SOON = 1  # seconds after the last change
LATEST = 10  # seconds after the first one, for who never stops typing


class Session:
    """window has folder, open_notes, new_note, settings, use_settings, panel_state,
    memory, edited and say. panel is how the last session left the panel, for once the
    notes are there.

    A vault belongs to the first window on it, and so does a note with unsaved text,
    from the first change until it is saved."""

    def __init__(self, window, profile):
        self._window = window
        self._profile = profile
        self.panel = None
        self._over = False
        self._vault = None  # without this, notes without a name are not kept
        self._notes = {}  # the NoteFiles of notes with unsaved text, by their path
        self._stored = None  # what open() found, for restore()
        self._news = ""
        self._timer = 0
        self._waiting_since = 0
        self._told = set()  # what could not be stored

    @property
    def active(self):
        """Does it keep everything, also notes without a name?"""
        return self._vault is not None

    # --- bringing it back

    def open(self, folder):
        """Returns why this window can't have the session of a folder, or ""."""
        try:
            files = VaultFiles(self._profile.vault(folder), folder)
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
        self._vault = files
        return ""

    def let_go(self):
        """Store nothing any more, and leave it to other windows."""
        self._over = True
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        if self._vault:
            self._vault.close()
            self._vault = None
        for files in self._notes.values():
            files.close()
        self._notes = {}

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
            if one.path:
                note, problem = self.open_note(one.path)
            else:
                note, problem = self._open_nameless(one.id)
            if note:
                note.id = one.id
                if one.mode != "live":
                    note.set_mode(one.mode)
                note.show_offset(one.cursor)
            if problem:
                name = one.path.name if one.path else "a note without a name"
                problems.setdefault(problem, []).append(name)
        ids = {note.id for note in window.open_notes}
        window.edited.entries = [
            one for one in stored.edited if one.path or one.note in ids
        ]
        return "; ".join(f"{', '.join(who)}: {what}" for what, who in problems.items())

    def _open_nameless(self, note_id):
        try:
            text = self._vault.text(note_id)
        except (OSError, UnicodeDecodeError):
            return None, f"its text can't be read from {self._vault.place}"
        note = self._window.new_note()
        note.fill_unsaved(text, None)
        return note, ""

    def open_note(self, path, start=False):
        """Open a note that isn't open yet, with its unsaved text if there is any.
        start one that doesn't exist. Returns the note, or None if that fails, and what
        is wrong, or ""."""
        unsaved, problem = self._find_unsaved(path)
        text, on_disk = unsaved[:2] if unsaved else (None, None)
        data = None
        try:
            data = read(path)
        except OSError as error:
            problem = f"can't open it, {error.strerror}"
            if text is None:
                return None, problem
        if text is None:
            if data is None and not start:
                return None, problem  # the file is gone, and nothing was unsaved
            try:
                text = as_text(data or b"")
            except UnicodeDecodeError:
                return None, "not a text file"
            saved = True
        else:
            saved = data == text.encode()

        note = self._window.new_note()
        note.path = path
        if saved:
            note.fill(text, data)
            if unsaved:
                note.set_unwritten(unsaved.base, unsaved.asides)
            return note, problem
        note.set_unwritten(unsaved.base, unsaved.asides)
        if data is None and not problem:
            note.fill_unsaved(text, None)
            if on_disk:
                problem = "the file is gone, your text is still here"
        else:
            note.fill_unsaved(text, on_disk)
            if not problem and fingerprint(data) != on_disk:
                problem = "changed on disk (:w! keeps your text, :e! takes the file)"
        note.seen = fingerprint(data)  # what there is to say about it is said here
        return note, problem

    def _find_unsaved(self, path):
        """What an earlier window left of a note, or None, and what is wrong, or ""."""
        place = self._profile.note(path)
        files = None
        try:
            if path in self._notes:
                self._clear(path)  # it was closed a moment ago, without its changes
            if not NoteFiles.has_text(place):
                return None, ""
            files = NoteFiles(place)
            found = files.load()
        except InUse:
            return None, "has unsaved changes in another window"
        except (OSError, UnicodeDecodeError):
            if files:
                files.close()
            return None, f"its unsaved text can't be read from {place}"
        if not found:  # another window was quicker
            files.close()
            return None, ""
        self._notes[path] = files
        return found, ""

    # --- storing it

    def touch(self):
        """Something changed, so store it soon."""
        if self._over:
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
            self._told.discard("session")
        except OSError as error:
            self._tell_once("session", f"the session can't be stored: {error.strerror}")
        return GLib.SOURCE_REMOVE

    def _tell_once(self, about, text):
        if about not in self._told:
            self._told.add(about)
            self._window.say(text)

    def _store(self, dropped=()):
        """Returns the notes with changes that could not be kept."""
        notes, texts, lost = [], {}, []
        unsaved = set()  # paths
        for note in self._window.open_notes:
            changed = note.modified and note not in dropped
            if note.path:
                if changed and self._store_text(note):
                    unsaved.add(note.path)
                elif changed:
                    lost.append(note)
            elif note.blank or not changed:
                continue  # such as what :help shows, as long as it was not edited
            else:
                texts[note.id] = note.text
                if not self._vault:
                    lost.append(note)
            mode = note.preview.mode
            notes.append(StoredNote(note.id, note.path, note.cursor_offset, mode))
        for path in self._notes.keys() - unsaved:
            self._clear(path)
        if self._vault:
            window = self._window
            memory = window.memory
            typed = StoredTyped(list(memory.commands), list(memory.searches))
            stored = Stored(
                notes, window.settings, window.panel_state, typed, window.edited.entries
            )
            self._vault.store(stored, texts)
        return lost

    def _store_text(self, note):
        """Returns False if another window keeps other changes to this note."""
        files = self._notes.get(note.path)
        if not files:
            try:
                files = NoteFiles(self._profile.note(note.path))
            except InUse:
                name = note.path.name
                text = f"{name}: not kept, it has unsaved changes in another window too"
                self._tell_once(note.id, text)
                return False
            try:
                self._make_room(note, files)
            except OSError:
                files.close()  # and don't write over it
                raise
            self._notes[note.path] = files
        files.store(Unsaved(note.text, note.on_disk, note.base, list(note.asides)))
        self._told.discard(note.id)
        return True

    def _make_room(self, note, files):
        """Another window may have left other changes since this note was opened."""
        try:
            found = files.load()
            other = found is not None and found.text != note.text
        except UnicodeDecodeError:
            other = True
        if other:
            aside = short(files.put_aside())
            self._window.say(f"{note.path.name}: older unsaved text is now in {aside}")

    def _clear(self, path):
        """The note was saved, or closed without its changes."""
        files = self._notes[path]
        files.clear()
        files.close()
        del self._notes[path]

    def finish(self, dropped=()):
        """Before the window closes. Unsaved changes in dropped are not kept. Returns
        the notes with other changes that would get lost. Without any, it is over."""
        if self._over:
            return []
        try:
            lost = self._store(dropped)
        except OSError:
            notes = self._window.open_notes
            lost = [note for note in notes if note.modified and note not in dropped]
        if lost:
            self.touch()  # the window stays, and so do the changes in dropped
        else:
            self.let_go()
        return lost

    def has_unsaved(self, path):
        """Is there unsaved text of this note, from any session?"""
        return (self._profile.note(path) / "unsaved.md").exists()

    def files_moved(self, changes):
        """Follow notes that got another name or place, before the window does, and
        delete the history of those in the trash. Returns what went wrong, or ""."""
        # First, because another note can get the name of one in the trash.
        left = self._clear_trashed(changes)
        problem = ""
        try:
            self._profile.move(changes.moves)
        except OSError as error:
            problem = f"history and unsaved text did not move along: {error.strerror}"
        notes, self._notes = self._notes, {}
        for path, files in notes.items():
            new = changes.relocate(path)
            if problem and new != path:
                # What is there stays there, under the old name. The note is still open,
                # so _store() soon keeps its text under the new one.
                files.close()
                continue
            files.place = self._profile.note(new)
            self._notes[new] = files
        return "; ".join(filter(None, (left, problem)))

    def _clear_trashed(self, changes):
        """Only the history. Unsaved text did not go to the trash with the file, so this
        would be the last of it."""
        try:
            for path in changes.trash:
                for note in self._profile.known_notes(path):
                    if goes(note, changes):
                        Versions(self._profile.note(note)).clear()
        except OSError as error:
            return f"some history was not deleted: {error.strerror}"
        return ""
