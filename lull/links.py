# SPDX-License-Identifier: GPL-3.0-or-later
"""Links between notes: where they lead, and what is suggested while typing one."""

import os
import re
import time
from functools import lru_cache
from urllib.parse import quote, unquote

from lull.files import find_notes, note_path, read
from lull.markdown_spans import parse
from lull.preview import anchors
from lull.suggestions import Source, Suggestion

# A link that is being typed, up to its address. ![ is an image, not a link.
LINK = r"(?<!!)\[(?:[^\[\]]|\[[^\[\]]*\])*\]\("
TO_NOTE = re.compile(LINK + r"(?P<typed>[^()#]*)$")
TO_HEADING = re.compile(LINK + r"(?P<note>[^()#]*)#(?P<typed>[^()]*)$")
# What is there already after the cursor. A heading after the note's name stays.
REST_OF_NOTE = re.compile(r"[^()\s#]*(?:\)|(?=#))")
REST_OF_HEADING = re.compile(r"[^()\s]*\)")
FRESH = 5  # seconds before looking for notes again, so not for every letter


def linked_path(note, name, folder):
    """The file that the address in a link means, without its #heading."""
    return note_path(note.path.parent if note.path else folder, unquote(name))


class LinkSuggestions:
    """window has folder, open_notes and find_note."""

    def __init__(self, window):
        self._window = window
        self._found = []
        self._found_at = None
        self._found_in = None

    def sources(self, note):
        """For the note that the link is typed in."""

        def headings(place):
            if note.preview.in_code():
                return []
            if not place["note"]:
                found = note.preview.anchors(but_here=True)
            else:
                found = self._headings(note, place["note"])
            return [Suggestion(*anchor) for anchor in found]

        def notes(_place):
            return [] if note.preview.in_code() else self._notes(note)

        return [
            Source(TO_HEADING, REST_OF_HEADING, ")", headings),
            Source(TO_NOTE, REST_OF_NOTE, ")", notes, goes_on="#"),
        ]

    def image_path(self, note, target):
        """The file that an image's address means, or None if it is on the web."""
        if re.match(r"[a-z][a-z0-9+.-]*:", target, re.IGNORECASE):
            return None
        folder = note.path.parent if note.path else self._window.folder
        return folder / unquote(target)

    def _notes(self, note):
        """Every other note: open ones first, then those in the same folder."""
        window = self._window
        now = time.monotonic()
        if self._found_in != window.folder or now - self._found_at > FRESH:
            self._found, self._found_at = find_notes(window.folder), now
            self._found_in = window.folder
        here = note.path.parent if note.path else window.folder
        others = [one.path for one in window.open_notes if one.path]
        beside = [path for path in self._found if path.parent == here]
        # Each only once, where it comes first.
        paths = dict.fromkeys([*others, *beside, *self._found])
        return [self._suggestion(path, here) for path in paths if path != note.path]

    def _suggestion(self, path, here):
        root = self._window.folder
        inside = path.relative_to(root) if root in path.parents else path
        folder = "" if path.parent == root else str(inside.parent)
        # An address has no spaces or brackets. Other letters stay easy to read.
        address = re.sub(
            r"[\s()<>%#\\]", lambda sign: quote(sign[0]), os.path.relpath(path, here)
        )
        names = path.stem, str(inside), str(inside.with_suffix(""))
        return Suggestion(path.name, address, folder, names=names)

    def _headings(self, note, name):
        """Those of the note that an address leads to, if it leads to one."""
        try:
            path = linked_path(note, name, self._window.folder)
            linked = self._window.find_note(path)
            if linked:
                return linked.preview.anchors()  # with what is not saved yet
            return _headings_on_disk(path, path.stat().st_mtime_ns)
        except (OSError, ValueError, RuntimeError):  # such as ~ and an unknown user
            return []


@lru_cache(maxsize=16)
def _headings_on_disk(path, _changed):
    """_changed is only there to read a file again after it was saved."""
    text = (read(path) or b"").decode()
    return anchors(parse(text, lambda _language, _code: ()))
