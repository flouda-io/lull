# SPDX-License-Identifier: GPL-3.0-or-later
"""The text and the caret of what is typed in the bottom line: a search or a ":"
command."""

import re

from gi.repository import Gdk

ENDED, CHANGED, MOVED = "ended", "changed", "moved"
LEFT = (Gdk.KEY_Left, Gdk.KEY_KP_Left)
RIGHT = (Gdk.KEY_Right, Gdk.KEY_KP_Right)
HOME = (Gdk.KEY_Home, Gdk.KEY_KP_Home)
END = (Gdk.KEY_End, Gdk.KEY_KP_End)
DELETE = (Gdk.KEY_Delete, Gdk.KEY_KP_Delete)
WORD_BEFORE = re.compile(r"(\w+|[^\w\s]+|)\s*$")
WORD_AFTER = re.compile(r"\s*(\w+|[^\w\s]+|)")


def is_escape(keyval, char, ctrl):
    return keyval == Gdk.KEY_Escape or (ctrl and char in ("[", "c"))


class TypedLine:
    def __init__(self):
        self.set("")

    def set(self, text):
        """Start with this, and the caret after it."""
        self._before, self._after = text, ""

    @property
    def text(self):
        return self._before + self._after

    @property
    def after_caret(self):
        """How many letters come after the caret."""
        return len(self._after)

    def key(self, keyval, char, ctrl):
        """What a key did: CHANGED the text, MOVED the caret, or ENDED the typing, which
        is Backspace in an empty line. None if it did nothing."""
        old = self._before, self._after
        before, after = old
        if keyval == Gdk.KEY_BackSpace or (ctrl and char == "h"):
            if not before and not after:
                return ENDED
            whole_word = ctrl and keyval == Gdk.KEY_BackSpace
            before = WORD_BEFORE.sub("", before, count=1) if whole_word else before[:-1]
        elif keyval in DELETE:
            after = WORD_AFTER.sub("", after, count=1) if ctrl else after[1:]
        elif ctrl and char == "u":
            before = ""
        elif ctrl and char == "w":
            before = WORD_BEFORE.sub("", before, count=1)
        elif keyval in LEFT:
            place = WORD_BEFORE.search(before).start() if ctrl else len(before) - 1
            before, after = _split(before + after, max(0, place))
        elif keyval in RIGHT:
            steps = WORD_AFTER.match(after).end() if ctrl else 1
            before, after = _split(before + after, len(before) + steps)
        elif keyval in HOME or (ctrl and char == "b"):
            before, after = "", before + after
        elif keyval in END or (ctrl and char == "e"):
            before, after = before + after, ""
        elif not ctrl and char and char.isprintable():
            before += char
        self._before, self._after = before, after
        if before + after != "".join(old):
            return CHANGED
        return MOVED if (before, after) != old else None


def _split(text, place):
    return text[:place], text[place:]
