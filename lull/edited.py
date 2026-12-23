# SPDX-License-Identifier: GPL-3.0-or-later
"""Which notes were edited in a vault, for the Recent tab."""

from pathlib import Path
from typing import NamedTuple

MOST = 100


class Edited(NamedTuple):
    """One of the two is None: a note without a name goes by its id."""

    note: str | None
    path: Path | None


class EditedNotes:
    def __init__(self):
        self.entries = []  # the latest one first

    def add(self, note):
        """It was edited or written just now. Returns False if it was in the list already."""
        entry = _entry(note)
        if self.entries and self.entries[0] == entry:
            return False  # for every other letter that is typed
        others = [one for one in self.entries if one != entry]
        new = len(others) == len(self.entries)
        self.entries = [entry, *others][:MOST]
        return new

    def remove(self, entries):
        self.entries = [one for one in self.entries if one not in entries]

    def forget(self, note):
        """It is closed or gets a name, so nothing goes by its id any more."""
        self.remove([Edited(note.id, None)])

    def relocate(self, relocate):
        """Files moved. relocate returns where a path is now."""
        entries = [
            one._replace(path=relocate(one.path)) if one.path else one
            for one in self.entries
        ]
        self.entries = list(dict.fromkeys(entries))


def _entry(note):
    return Edited(None, note.path) if note.path else Edited(note.id, None)
