# SPDX-License-Identifier: GPL-3.0-or-later
"""The panel's list of notes that were edited in this vault, the latest one on top."""

from lull.note_list import NoteList


class Recent(NoteList):
    """window also has open_notes, edited, bring_up and forget_edited."""

    name = "Recent"
    icon = "document-open-recent-symbolic"
    refusal = "not here: Enter opens a note, dd takes it off this list"

    def _find_items(self):
        """Without notes that are gone. They come back if their file does."""
        entries = self._window.edited.entries
        return [one for one in entries if self._note(one) or _is_there(one.path)]

    def _note(self, entry):
        for note in self._window.open_notes:
            if note.path == entry.path if entry.path else note.id == entry.note:
                return note
        return None

    def _path(self, entry):
        return entry.path

    def _go_to(self, entry):
        self._window.bring_up(entry.note, entry.path)

    def _take_off(self, entries):
        self._window.forget_edited(entries)


def _is_there(path):
    return path is not None and path.is_file()
