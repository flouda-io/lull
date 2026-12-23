# SPDX-License-Identifier: GPL-3.0-or-later
"""Search as you type. Only vim.py uses this.

GtkSourceView's own search skips hidden text but still counts it, so it finds the
wrong places in a live preview. This one always searches the note's full text.
"""

import re
from bisect import bisect_left, bisect_right

from gi.repository import Gdk, GLib


class Search:
    """go_to(offset) moves vim's cursor for real, on_change updates the status."""

    def __init__(self, view, colors, go_to, on_change):
        self._view = view
        self._buffer = buffer = view.get_buffer()
        self._go_to = go_to
        self._on_change = on_change
        # Every match, and the one we would jump to. The later tag wins.
        self._match = buffer.create_tag(None, **colors["match"])
        self._current = buffer.create_tag(None, **colors["current"])

        self._pattern = None  # the last search, for n and N
        self._backward = False
        self._shown = False  # are matches highlighted?
        self._idle = 0

        self.typing = False
        self._view.set_searching(False)
        self._typed = ""
        self._typed_backward = False
        self._found = True
        self._history = []
        self._history_place = 0
        self._start = None  # cursor, other end of the selection, scroll position
        buffer.connect("changed", self._on_changed)

    @property
    def status(self):
        """What is being typed, and a remark about it."""
        line = ("?" if self._typed_backward else "/") + self._typed
        return line, "" if self._found else "no match"

    # --- typing a search

    def begin(self, backward):
        self.typing = True
        self._view.set_searching(True)
        self._typed = ""
        self._typed_backward = backward
        self._found = True
        self._history_place = len(self._history)
        self._start = (
            self._offset(self._buffer.get_insert()),
            self._offset(self._buffer.get_selection_bound()),
            self._view.get_vadjustment().get_value(),
        )
        self._unhighlight()
        self._on_change()

    def type(self, keyval, char, ctrl):
        """Take one key of the search being typed."""
        if keyval == Gdk.KEY_Escape or (ctrl and char in ("[", "c")):
            self._cancel()
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._accept()
        elif keyval == Gdk.KEY_BackSpace or (ctrl and char == "h"):
            if self._typed:
                self._change(self._typed[:-1])
            else:
                self._cancel()
        elif ctrl and char == "u":
            self._change("")
        elif ctrl and char == "w":
            self._change(re.sub(r"(\w+|[^\w\s]+|)\s*$", "", self._typed, count=1))
        elif keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            self._recall(-1 if keyval == Gdk.KEY_Up else 1)
        elif not ctrl and char.isprintable():
            self._change(self._typed + char)

    def _recall(self, step):
        place = self._history_place + step
        if 0 <= place <= len(self._history):
            self._history_place = place
            self._change([*self._history, ""][place])

    def _change(self, typed):
        self._typed = typed
        cursor, _, _ = self._start
        matches = self._highlight(_compile(typed))
        match = _next(matches, cursor, self._typed_backward)
        self._found = match is not None or not typed
        if match:
            self._buffer.apply_tag(self._current, *map(self._iter, match))
            self._show(match[0])
        else:
            self._restore()
        self._on_change()

    def _show(self, offset):
        """Look at a match. The cursor is only borrowed until Enter or Escape."""
        cursor, other, _ = self._start
        where = self._iter(offset)
        end = where if cursor == other else self._iter(other)
        self._buffer.select_range(where, end)
        self._scroll()

    def _restore(self):
        cursor, other, scroll = self._start
        self._buffer.select_range(self._iter(cursor), self._iter(other))
        self._view.get_vadjustment().set_value(scroll)

    def _cancel(self):
        self.typing = False
        self._view.set_searching(False)
        self._unhighlight()
        self._restore()
        self._on_change()

    def _accept(self):
        self.typing = False
        self._view.set_searching(False)
        typed = self._typed
        self._restore()  # so that vim remembers where the jump started
        if typed:
            if typed in self._history:
                self._history.remove(typed)
            self._history.append(typed)
            self._pattern = _compile(typed)
        # Like vim, an empty search repeats the last one.
        self._backward = self._typed_backward
        self.repeat()
        self._on_change()

    # --- moving between matches

    def repeat(self, reverse=False, count=1):
        """n and N. Shows the matches again if Escape hid them."""
        if self._pattern is None:
            return
        matches = self._highlight(self._pattern)
        if not matches:
            return
        offset = self._offset(self._buffer.get_insert())
        for _ in range(min(count, len(matches))):
            offset = _next(matches, offset, self._backward != reverse)[0]
        self._go_to(offset)
        self._scroll()

    def word(self, backward, count=1):
        """* and #: search for the word under or after the cursor."""
        cursor = self._buffer.get_iter_at_mark(self._buffer.get_insert())
        column = cursor.get_line_offset()
        line_start = cursor.get_offset() - column
        line = self._text()[line_start:].partition("\n")[0]
        for word in re.finditer(r"\w+", line):
            if word.end() > column:
                self._pattern = re.compile(rf"\b{re.escape(word[0])}\b")
                self._backward = backward
                if backward and word.start() < column:
                    count += 1  # the first match back is this very word
                self.repeat(count=count)
                return

    def clear(self):
        """Hide the matches. n and N still know what to look for."""
        self._unhighlight()

    # --- highlighting

    def _highlight(self, pattern):
        """Show every match and return them as (start, end) offsets."""
        self._unhighlight()
        if pattern is None:
            return []
        matches = [m.span() for m in pattern.finditer(self._text()) if m[0]]
        for start, end in matches:
            self._buffer.apply_tag(self._match, self._iter(start), self._iter(end))
        self._shown = bool(matches)
        return matches

    def _unhighlight(self):
        for tag in (self._match, self._current):
            self._buffer.remove_tag(tag, *self._buffer.get_bounds())
        self._shown = False

    def _on_changed(self, _buffer):
        if self._shown and not self._idle:
            self._idle = GLib.idle_add(self._refresh)

    def _refresh(self):
        self._idle = 0
        if self._shown and not self.typing:
            self._highlight(self._pattern)
            self._shown = True  # an edit may bring matches back
        return GLib.SOURCE_REMOVE

    # --- the buffer

    def _text(self):
        # True: include hidden characters, so that offsets are right.
        return self._buffer.get_text(*self._buffer.get_bounds(), True)

    def _iter(self, offset):
        return self._buffer.get_iter_at_offset(offset)

    def _offset(self, mark):
        return self._buffer.get_iter_at_mark(mark).get_offset()

    def _scroll(self):
        self._view.scroll_to_mark(self._buffer.get_insert(), 0.15, False, 0, 0)


def _compile(typed):
    """A half-typed pattern such as "foo(" is searched for as plain text."""
    if not typed:
        return None
    try:
        return re.compile(typed, re.MULTILINE)
    except re.error:
        return re.compile(re.escape(typed))


def _next(matches, offset, backward):
    """The next match from offset, going around the end of the note."""
    if not matches:
        return None
    starts = [start for start, _ in matches]
    if backward:
        return matches[bisect_left(starts, offset) - 1]
    return matches[bisect_right(starts, offset) % len(matches)]
