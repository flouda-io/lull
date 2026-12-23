# SPDX-License-Identifier: GPL-3.0-or-later
"""Remembers which file each line of the explorer stands for, while the lines are
edited. Only explorer.py uses this.

A line keeps its origin while its text changes. A line that is cut and pasted
gets its origin back, recognized by its name.
"""

UNCLEAR = object()  # the origin of a copy that could be of two different files
MOST_CUTS = 100


class LineOrigins:
    def __init__(self, buffer):
        self._buffer = buffer
        self.of = [None]  # for every line of the buffer
        self.inserted = None  # the first and last line of what was inserted lately
        self.paused = False  # for changes that keep track of the origins themselves
        self.copying = False  # is what gets inserted now a copy of another line?
        self._cuts = []  # each a list of (name, origin), the newest last
        self._hidden = []  # the same for lines of closed folders
        buffer.connect("insert-text", self._on_insert)
        buffer.connect("delete-range", self._on_delete)

    def reset(self, origins):
        self.of = origins or [None]
        self._cuts.clear()
        self._hidden.clear()

    def show(self, row, origins):
        """Add lines from this row on."""
        self.of[row:row] = origins

    def hide(self, first, last, remember):
        """Take out lines. Remember them if they may have been copied."""
        if remember:
            self._hidden += self._named(range(first, last + 1))
        del self.of[first : last + 1]

    # Both of these run before the text itself changes.

    def _on_insert(self, _buffer, where, text, length):
        if self.paused:
            return
        # Only this many bytes get inserted. Vim leaves out the last line break so.
        text = text.encode()[:length].decode()
        row, at_start = where.get_line(), where.starts_line()
        line = self._line(row)
        pieces = text.split("\n")
        if len(pieces) == 1:
            if not line.strip() and len(text) > 1:  # pasted, not typed
                self.of[row] = self._find(pieces)[0] or self.of[row]
                self._note_inserted(row, row)
            return

        rest = line[where.get_line_offset() :]
        if at_start:
            found = self._find(pieces)
            self.of[row:row] = found[:-1]
            last = row + len(pieces) - 1
            if not line.strip() and pieces[-1].strip():
                self.of[last] = found[-1] or self.of[last]
                self._note_inserted(row, last)
            else:
                self._note_inserted(row, last - 1)
        else:
            pieces[-1] += rest
            self.of[row + 1 : row + 1] = self._find(pieces[1:])
            self._note_inserted(row + 1, row + len(pieces) - 1)

    def _note_inserted(self, first, last):
        if self.inserted:
            first, last = min(first, self.inserted[0]), max(last, self.inserted[1])
        self.inserted = (first, last)

    def _on_delete(self, buffer, start, end):
        if self.paused:
            return
        start, end = sorted((start, end), key=lambda where: where.get_offset())
        first, last = start.get_line(), end.get_line()
        if first == last:
            cut = buffer.get_text(start, end, True).strip()
            if cut and cut == self._line(first).strip():
                self._remember([first])  # it may get pasted elsewhere
            return
        if start.starts_line() and end.starts_line():
            self._remember(range(first, last))
            del self.of[first:last]
            return
        whole = start.starts_line() and end.ends_line()
        self._remember(range(first if whole else first + 1, last + 1))
        del self.of[first + 1 : last + 1]

    def _remember(self, rows):
        cut = self._named(rows)
        if cut:
            self._cuts = [*self._cuts, cut][-MOST_CUTS:]

    def _named(self, rows):
        named = [(self._line(row).strip(), self.of[row]) for row in rows]
        return [(name, origin) for name, origin in named if name and origin]

    def _find(self, pieces):
        """The origins of new lines."""
        names = self._buffer.get_text(*self._buffer.get_bounds(), True).split("\n")
        lines = [
            (name.strip(), origin)
            for name, origin in zip(names, self.of, strict=False)
            if name.strip() and origin
        ]
        used = {origin for _, origin in lines}
        found = []
        for piece in pieces:
            origin = self._find_one(piece.strip(), lines, used)
            used.add(origin)
            found.append(origin)
        return found

    def _find_one(self, name, lines, used):
        if not name:
            return None
        cuts = [
            origin
            for cut in reversed(self._cuts)
            for cut_name, origin in cut
            if cut_name == name
        ]
        if not self.copying:
            for origin in cuts:
                if origin not in used:
                    return origin  # it moved here
        for others in (lines, self._hidden):
            same = {origin for other, origin in others if other == name}
            if len(same) > 1:
                return UNCLEAR
            if same:
                return same.pop()
        return cuts[0] if cuts else None

    def _line(self, row):
        start = self._buffer.get_start_iter()
        start.set_line(row)
        end = start.copy()
        if not end.ends_line():
            end.forward_to_line_end()
        return self._buffer.get_text(start, end, True)
