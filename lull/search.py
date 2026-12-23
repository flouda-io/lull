# SPDX-License-Identifier: GPL-3.0-or-later
"""Search as you type. Only vim.py uses this.

GtkSourceView's own search skips hidden text but still counts it, so it finds the
wrong places in a live preview. This one always searches the note's full text.
"""

import re
from bisect import bisect_left, bisect_right

from gi.repository import Gdk, GLib

from lull.pattern import compile_pattern
from lull.typed_line import CHANGED, ENDED, MOVED, TypedLine, is_escape


class Search:
    """go_to(offset) moves vim's cursor for real, on_change updates the status.
    before_search is told what will be searched for, so it can add text that was left
    out: begin(), type(pattern), cancel(), and repeat(pattern) for a finished search."""

    def __init__(self, view, colors, go_to, on_change, memory, before_search=None):
        self._view = view
        self._buffer = buffer = view.get_buffer()
        self._go_to = go_to
        self._on_change = on_change
        self._before = before_search
        # Every match, and the one we would jump to. The later tag wins.
        self._match = buffer.create_tag(None, **colors["match"])
        self._current = buffer.create_tag(None, **colors["current"])
        view.search_tags = (self._match, self._current)

        self._memory = memory
        self._pattern = None  # the one that is highlighted here
        self._shown = False  # are matches highlighted?
        self._idle = 0

        self.typing = False
        self._view.set_typing_below(False)
        self._line = TypedLine()
        self._typed_backward = False
        self._found = True
        self._history = memory.searches
        self._history_place = 0
        # Where the cursor and the other end of the selection were, and the scroll
        # position. Marks, because before_search can move the text.
        start = buffer.get_start_iter()
        self._start = [buffer.create_mark(None, start, True) for _ in range(2)]
        self._start_scroll = 0
        buffer.connect("changed", self._on_changed)

    @property
    def status(self):
        """What is being typed, and a remark about it."""
        line = ("?" if self._typed_backward else "/") + self._line.text
        return line, "" if self._found else "no match"

    @property
    def after_caret(self):
        return self._line.after_caret

    # --- typing a search

    def begin(self, backward):
        self.typing = True
        self._view.set_typing_below(True)
        self._line.set("")
        self._typed_backward = backward
        self._found = True
        self._history_place = len(self._history)
        marks = self._buffer.get_insert(), self._buffer.get_selection_bound()
        for start, mark in zip(self._start, marks, strict=True):
            self._buffer.move_mark(start, self._buffer.get_iter_at_mark(mark))
        self._start_scroll = self._view.get_vadjustment().get_value()
        if self._before:
            self._before.begin()
        self._unhighlight()
        self._on_change()

    def type(self, keyval, char, ctrl):
        """Take one key of the search being typed."""
        if is_escape(keyval, char, ctrl):
            self._cancel()
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._accept()
        elif keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            self._recall(-1 if keyval == Gdk.KEY_Up else 1)
        else:
            done = self._line.key(keyval, char, ctrl)
            if done == ENDED:
                self._cancel()
            elif done == CHANGED:
                self._change()
            elif done == MOVED:
                self._on_change()

    def _recall(self, step):
        place = self._history_place + step
        if 0 <= place <= len(self._history):
            self._history_place = place
            self._line.set([*self._history, ""][place])
            self._change()

    def _change(self):
        typed = self._line.text
        pattern = compile_pattern(typed)
        if self._before:
            self._before.type(pattern if len(typed) > 1 else None)
        matches = self._highlight(pattern)
        match = _next(matches, self._offset(self._start[0]), self._typed_backward)
        self._found = match is not None or not typed
        if match:
            self._buffer.apply_tag(self._current, *map(self._iter, match))
            self._show(match[0])
        else:
            self._restore()
        self._on_change()

    def _show(self, offset):
        """Look at a match. The cursor is only borrowed until Enter or Escape."""
        cursor, other = map(self._offset, self._start)
        where = self._iter(offset)
        end = where if cursor == other else self._iter(other)
        self._buffer.select_range(where, end)
        self._scroll()

    def _restore(self):
        cursor, other = map(self._offset, self._start)
        self._buffer.select_range(self._iter(cursor), self._iter(other))
        self._view.get_vadjustment().set_value(self._start_scroll)

    def _cancel(self):
        self.typing = False
        self._view.set_typing_below(False)
        self._unhighlight()
        if self._before:
            self._before.cancel()
        self._restore()
        self._on_change()

    def _accept(self):
        self.typing = False
        self._view.set_typing_below(False)
        typed = self._line.text
        self._restore()  # so that vim remembers where the jump started
        if typed:
            self._memory.add_search(typed)
            self._memory.pattern = compile_pattern(typed)
        # Like vim, an empty search repeats the last one.
        self._memory.backward = self._typed_backward
        self.repeat()
        self._on_change()

    # --- moving between matches

    def repeat(self, reverse=False, count=1):
        """n and N. Shows the matches again if Escape hid them."""
        if self._memory.pattern is None:
            return
        if self._before:
            self._before.repeat(self._memory.pattern)
        matches = self._highlight(self._memory.pattern)
        if not matches:
            return
        offset = self._offset(self._buffer.get_insert())
        for _ in range(min(count, len(matches))):
            offset = _next(matches, offset, self._memory.backward != reverse)[0]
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
                self._memory.pattern = re.compile(rf"\b{re.escape(word[0])}\b")
                self._memory.backward = backward
                if backward and word.start() < column:
                    count += 1  # the first match back is this very word
                self.repeat(count=count)
                return

    def show_matches(self):
        """Show those of the last search, which may be from the panel. Returns their
        offsets."""
        return self._highlight(self._memory.pattern)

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
        self._pattern = pattern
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


def _next(matches, offset, backward):
    """The next match from offset, going around the end of the note."""
    if not matches:
        return None
    starts = [start for start, _ in matches]
    if backward:
        return matches[bisect_left(starts, offset) - 1]
    return matches[bisect_right(starts, offset) % len(matches)]
