# SPDX-License-Identifier: GPL-3.0-or-later
"""The panel's list of open notes, the one used last on top."""

from lull.note_list import NoteList


class OpenNotes(NoteList):
    """window also has open_notes, go_to_note, close_note and save_note."""

    name = "Open"
    icon = "text-x-generic-symbolic"
    refusal = "not here: Enter goes to a note, dd closes it"

    def _find_items(self):
        return self._window.open_notes

    def _note(self, note):
        return note

    def _path(self, note):
        return note.path

    def _go_to(self, note):
        self._window.go_to_note(note)

    def _take_off(self, notes):
        """Close these, or none of them if the answer is to stay."""
        unsaved = [note for note in notes if note.modified]
        if not unsaved:
            self._close_now(notes)
            return
        answers = {"d": lambda: self._close_now(notes)}
        save = ""
        if all(note.path for note in unsaved):  # or else there is no name to save it as
            answers["w"] = lambda: self._save(unsaved) and self._close_now(notes)
            save = "w save, "
        if len(unsaved) == 1:
            who = f"{unsaved[0].title} has"
        else:
            who = f"{len(unsaved)} notes have"
        self._ask(f"{who} unsaved changes: {save}d drop, Esc stay", answers)

    def _save(self, notes):
        return all(self._window.save_note(note=note) for note in notes)

    def _close_now(self, notes):
        # The one in sight last, so that no other of these takes its place.
        for note in sorted(notes, key=lambda note: note is self._window.note):
            self._window.close_note(note, force=True)
