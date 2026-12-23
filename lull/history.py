# SPDX-License-Identifier: GPL-3.0-or-later
"""The places that Ctrl+O and Ctrl+I go through."""

from pathlib import Path
from typing import NamedTuple


class Place(NamedTuple):
    note: str  # the id of the open note
    path: Path | None  # to open it again, unless it has no name
    offset: int


class History:
    def __init__(self):
        self.back = []
        self.forward = []

    def remember(self, place):
        self.back.append(place)
        self.forward.clear()

    def forget(self, note):
        """It is closed, and without a name it can't come back."""
        for places in (self.back, self.forward):
            places[:] = [p for p in places if p.path or p.note != note.id]

    def rename(self, note):
        """It just got its name."""
        for places in (self.back, self.forward):
            places[:] = [
                p._replace(path=note.path) if p.note == note.id else p for p in places
            ]

    def relocate(self, relocate):
        """Files moved. relocate returns where a path is now."""
        for places in (self.back, self.forward):
            places[:] = [
                p._replace(path=relocate(p.path)) if p.path else p for p in places
            ]
