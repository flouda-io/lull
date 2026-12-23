# SPDX-License-Identifier: GPL-3.0-or-later
"""Visual block mode. Only vim.py uses this.

GtkSourceView has a visual block mode in name only: it selects nothing. Here the
built-in input stays in normal mode and keeps moving the cursor. We draw the
block between the cursor and an anchor, and do the block edits ourselves.
"""

from gi.repository import Gdk

MOTIONS = set("hjklwbeWBEG0123456789$^_|{}()%nN;,*#/?HLM+-")
MOTION_KEYS = {
    Gdk.KEY_Left,
    Gdk.KEY_Right,
    Gdk.KEY_Up,
    Gdk.KEY_Down,
    Gdk.KEY_Home,
    Gdk.KEY_End,
}
CASES = {"~": str.swapcase, "u": str.lower, "U": str.upper}


class VisualBlock:
    def __init__(self, view, send_key, set_raw_anchor, colors):
        self._buffer = view.get_buffer()
        self._send_key = send_key
        self._set_raw_anchor = set_raw_anchor
        self._tag = self._buffer.create_tag(None, **colors)
        self._anchor = self._buffer.create_mark(
            None, self._buffer.get_start_iter(), True
        )
        self.active = False
        self.register = []  # the lines of the last block yank or delete
        self._to_line_end = False  # after $, the block reaches every line's end
        self._waiting = ""  # a key such as f or r that needs one more
        self._insert = None  # what to repeat when insert mode ends
        self._buffer.connect("mark-set", self._on_mark_set)

    @property
    def inserting(self):
        return self._insert is not None

    @property
    def waiting(self):
        return bool(self._waiting)

    def start(self):
        self._buffer.move_mark(self._anchor, self._cursor())
        self.active = True
        self._to_line_end = False
        self._waiting = ""
        self._set_raw_anchor(self._anchor)
        self._draw()

    def stop(self):
        self.active = False
        self._set_raw_anchor(None)
        self._draw()

    def handle(self, keyval, char, ctrl):
        """Take one key. False passes it on to the built-in input."""
        if keyval == Gdk.KEY_Escape or (ctrl and char in ("[", "c")):
            self.stop()
            return False
        if self._waiting:
            return self._handle_second(char)
        if ctrl:
            if char == "v":
                self.stop()
                return True
            return char not in tuple("dufbey")
        if keyval in MOTION_KEYS:
            self._to_line_end = False
            return False
        if not char:
            # Shift and friends must pass. Anything else has no meaning here.
            return not 0xFE00 <= keyval <= 0xFE0F and not 0xFFE1 <= keyval <= 0xFFEE
        if char in "fFtTgr":
            self._waiting = char
            self._to_line_end = False
            return char == "r"
        if char in MOTIONS:
            if char not in "jk0123456789" or char == "0":
                self._to_line_end = char == "$"
            return False
        self._edit(char)
        return True

    def _handle_second(self, char):
        first, self._waiting = self._waiting, ""
        if not char:
            self._waiting = first  # only a Shift on its way to a capital
            return False
        if first == "r":
            if char.isprintable():
                self._replace(lambda text: char * len(text))
            return True
        if first == "g" and char not in "geE_":
            self._send_key(Gdk.KEY_Escape)
            return True
        return False

    def _edit(self, char):
        if char == "o":
            anchor = self._buffer.get_iter_at_mark(self._anchor)
            cursor = self._cursor()
            self._buffer.move_mark(self._anchor, cursor)
            self._buffer.place_cursor(anchor)
        elif char == "y":
            self._yank()
            self._finish_at_corner()
        elif char in "dx":
            self._yank()
            self._replace(lambda _: "")
        elif char in CASES:
            self._replace(CASES[char])
        elif char in "cIA":
            self._start_insert(char)
        elif char in "vV":
            self.stop()

    # --- the rectangle, in lines and character columns

    def _corners(self):
        """top, bottom, left, right. right is None when it is the line's end."""
        one = self._buffer.get_iter_at_mark(self._anchor)
        two = self._cursor()
        lines = sorted((one.get_line(), two.get_line()))
        columns = sorted((one.get_line_offset(), two.get_line_offset()))
        right = None if self._to_line_end else columns[1] + 1
        return *lines, columns[0], right

    def _parts(self):
        """The start and end of the block on each of its lines."""
        top, bottom, left, right = self._corners()
        return [
            (self._at(line, left), self._at(line, right))
            for line in range(top, bottom + 1)
        ]

    def _at(self, line, column):
        """A position on the line, or the line's end if it is too short."""
        where = self._buffer.get_start_iter()
        where.set_line(line)
        length = self._length(line)
        where.set_line_offset(length if column is None else min(column, length))
        return where

    def _length(self, line):
        end = self._buffer.get_start_iter()
        end.set_line(line)
        if not end.ends_line():
            end.forward_to_line_end()
        return end.get_line_offset()

    def _cursor(self):
        return self._buffer.get_iter_at_mark(self._buffer.get_insert())

    def _on_mark_set(self, buffer, _where, mark):
        if self.active and mark == buffer.get_insert():
            self._draw()

    def _draw(self):
        self._buffer.remove_tag(self._tag, *self._buffer.get_bounds())
        if self.active:
            for start, end in self._parts():
                self._buffer.apply_tag(self._tag, start, end)

    # --- edits

    def text(self):
        parts = [
            self._buffer.get_text(start, end, True) for start, end in self._parts()
        ]
        return "\n".join(parts)

    def ranges(self):
        """The offsets where the block starts and ends on each line."""
        return [(start.get_offset(), end.get_offset()) for start, end in self._parts()]

    def _yank(self):
        self.register = [
            self._buffer.get_text(start, end, True) for start, end in self._parts()
        ]

    def _finish_at_corner(self):
        top, _, left, _ = self._corners()
        self.stop()
        self._buffer.place_cursor(self._at(top, left))

    def _replace(self, change):
        """Run each line's part of the block through change, as one undo step."""
        top, bottom, left, right = self._corners()
        self.stop()
        self._buffer.begin_user_action()
        for line in range(top, bottom + 1):
            start, end = self._at(line, left), self._at(line, right)
            old = self._buffer.get_text(start, end, True)
            new = change(old)
            if new != old:
                self._buffer.delete(start, end)
                self._buffer.insert(self._at(line, left), new)
        self._buffer.place_cursor(self._at(top, left))
        self._buffer.end_user_action()

    def _start_insert(self, char):
        """c, I and A: type on the first line, then repeat it on the others."""
        top, bottom, left, right = self._corners()
        lines = list(range(top, bottom + 1))
        column = right if char == "A" else left
        if char != "A":
            # Like vim, leave out lines that end before the block starts.
            lines = [line for line in lines if self._length(line) > left]
        if not lines:
            self.stop()
            return

        # Closed in finish_insert, so that one undo takes everything back.
        self._buffer.begin_user_action()
        if char == "c":
            self._yank()
            self._replace(lambda _: "")
        elif column is not None:
            for line in lines:
                self._pad(line, column)
        self.stop()

        where = self._at(lines[0], column)
        self._buffer.place_cursor(where)
        marks = (
            self._buffer.create_mark(None, where, True),
            self._buffer.create_mark(None, where, False),
        )
        self._insert = (marks, lines[1:], column)
        if not self._send_key(Gdk.KEY_i):
            self.finish_insert()

    def finish_insert(self):
        marks, lines, column = self._insert
        self._insert = None
        start, end = (self._buffer.get_iter_at_mark(mark) for mark in marks)
        text = self._buffer.get_text(start, end, True)
        if text and "\n" not in text:
            for line in lines:
                self._buffer.insert(self._at(line, column), text)
        for mark in marks:
            self._buffer.delete_mark(mark)
        self._buffer.end_user_action()

    def paste(self, after):
        cursor = self._cursor()
        first, column = cursor.get_line(), cursor.get_line_offset()
        if after and not cursor.ends_line():
            column += 1
        width = max(len(text) for text in self.register)

        self._buffer.begin_user_action()
        for line, text in enumerate(self.register, first):
            if line >= self._buffer.get_line_count():
                self._buffer.insert(self._buffer.get_end_iter(), "\n")
            if text:
                self._pad(line, column)
            if self._length(line) > column:
                text = text.ljust(width)
            self._buffer.insert(self._at(line, column), text)
        self._buffer.place_cursor(self._at(first, column))
        self._buffer.end_user_action()

    def _pad(self, line, column):
        missing = column - self._length(line)
        if missing > 0:
            self._buffer.insert(self._at(line, None), " " * missing)
