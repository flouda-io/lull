# SPDX-License-Identifier: GPL-3.0-or-later
"""The panel's search in all notes: a note's name, and its lines with a match below it."""

import time
from bisect import bisect_left, bisect_right

from gi.repository import Gdk, GLib

from lull.list_tab import ListTab
from lull.pattern import compile_pattern
from lull.session_files import StoredSearch
from lull.typed_line import CHANGED, ENDED, MOVED, TypedLine, is_escape
from lull.vault_search import MOST, NotePaths, clean, search

STEP = 0.008  # seconds of searching between two looks at the keyboard
INDENT = "  "


class SearchTab(ListTab):
    """window has say, show_status, open_notes, show_match, bring_up, folder, and what
    ListTab._read_only_vim needs. memory is the VimMemory of the notes, so that n and N
    go on there."""

    name = "Search"
    icon = "system-search-symbolic"

    def __init__(self, window, looks, suggestion_list, memory):
        super().__init__(window, looks)
        self._match_tag = self._buffer.create_tag(None, **looks.matches["match"])
        self._memory = memory
        self._rows = []  # for each line: the note's id, its path and the offset
        self._names = {}  # the lines with a name, and the id of that note
        self._spots = []  # each match: its line and column here, and the offset
        self._left = None  # how the last session left it, until it is shown
        self._place = None  # the row to go back to, once it is found again
        self._typing = False
        self._line = TypedLine()
        self._history_place = 0
        self._searched = ""  # what the list is for
        self._paths = None
        self._steps = None  # the search that is going on
        self._idle = 0
        self._old = False  # does the list still show the search before this one?
        self._hits = 0
        self.view.set_editable(False)
        self.view.unsaved_rows = self._unsaved_rows
        self._vim = self._read_only_vim(
            looks,
            suggestion_list,
            follow=self._enter,
            refusal="not here: Enter goes to a line in its note",
        )

    # --- what the panel and the window ask for

    @property
    def ready(self):
        return not self._typing and super().ready

    @property
    def typing(self):
        return self._typing or super().typing

    @property
    def status(self):
        if self._typing:
            return f"/{self._line.text}", self._summary if self._searched else ""
        text, remark = super().status
        if remark or super().typing:
            return text, remark
        searched = f"/{self._searched}   " if self._searched else ""
        return text, searched + self._summary

    @property
    def after_caret(self):
        return self._line.after_caret if self._typing else super().after_caret

    @property
    def _summary(self):
        if not self._searched:
            return "/ to search all notes"
        if self._idle and (self._old or not self._hits):
            return "searching…"
        if not self._hits:
            return "no match"
        if self._hits >= MOST:
            return f"only the first {MOST} lines"
        notes = len(self._names)
        lines = f"{self._hits} line{'s' if self._hits > 1 else ''}"
        return f"{lines} in {notes} note{'s' if notes > 1 else ''}"

    @property
    def left(self):
        """What the session keeps of it: what to search for again, and the row that the
        cursor was on."""
        if self._left or not self._searched:
            return self._left
        row = self._place
        if not row and self._rows and not self._old:
            row = self._rows[self._row()]
        return StoredSearch(self._searched, *(row or (None, None, None)))

    @left.setter
    def left(self, left):
        """Before it is shown."""
        self._left = left

    def show(self):
        left, self._left = self._left, None
        if left:
            self._paths = NotePaths(self._window.folder)
            self._search_for(left.typed)
            self._place = left.note, left.path, left.offset
        self.refresh()

    def refresh(self):
        """The list stays as it was found. Only the dots change."""
        self.view.queue_draw()

    def clear(self):
        """Forget everything, for another vault."""
        self._end()
        self._left = None
        self._search_for("")

    def handle_key(self, keyval, state):
        """Must see every key first, like Vim's."""
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        code = Gdk.keyval_to_unicode(keyval)
        char = chr(code) if code else ""
        if self._typing:
            self._type(keyval, char, ctrl)
            return True
        normal = self._vim.ready and self._vim.status[0] == "normal"
        if char in ("/", "?") and normal and not ctrl:
            self.begin()
            return True
        if char and char in "nN" and normal and not ctrl:
            self._step_to_match(-1 if char == "N" else 1)
            return True
        return self._vim.handle_key(keyval, state)

    # --- typing

    def begin(self):
        """Type a new search. The list stays until there is something to look for."""
        if not self._typing:
            self._vim.leave()
        self._typing = True
        self._line.set("")
        self._history_place = len(self._memory.searches)
        self._paths = NotePaths(self._window.folder)
        self.view.set_typing_below(True)
        self._window.show_status()

    def _type(self, keyval, char, ctrl):
        history = self._memory.searches
        if is_escape(keyval, char, ctrl):
            self._end()
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._accept()
        elif keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            place = self._history_place + (-1 if keyval == Gdk.KEY_Up else 1)
            if 0 <= place <= len(history):
                self._history_place = place
                self._line.set([*history, ""][place])
                self._change()
        else:
            done = self._line.key(keyval, char, ctrl)
            if done == ENDED:
                self._end()
            elif done == CHANGED:
                self._change()
            elif done == MOVED:
                self._window.show_status()

    def _change(self):
        line = self._line.text
        # One letter is in nearly every line.
        self._search_for(line if len(line) > 1 else "")
        self._window.show_status()

    def _accept(self):
        line = self._line.text
        if line:
            if line != self._searched:
                self._search_for(line)  # a single letter, if that is what is wanted
            self._memory.add_search(line)
            self._remember()
        self._end()

    def _end(self):
        self._typing = False
        self.view.set_typing_below(False)
        self._window.show_status()

    def _remember(self):
        """For n and N in the notes."""
        self._memory.pattern = compile_pattern(self._searched)
        self._memory.backward = False

    # --- searching

    def _search_for(self, line):
        if self._idle:
            GLib.source_remove(self._idle)
            self._idle = 0
        self._searched = line
        self._hits = 0
        self._place = None
        pattern = compile_pattern(line)
        if not pattern:
            self._empty()
            return
        opened = (
            (note.id, note.path, note.text)
            for note in list(self._window.open_notes)
            if not note.blank
        )
        self._steps = search(pattern, opened, self._paths)
        self._old = True  # until the first match, so that the list doesn't flicker
        self._idle = GLib.idle_add(self._step)

    def _step(self):
        """Search for a moment, then let the keyboard and the screen have a turn."""
        until = time.monotonic() + STEP
        groups, done = [], True
        for group in self._steps:
            if group:
                groups.append(group)
            if time.monotonic() > until:
                done = False
                break
        if self._old and (groups or done):
            self._empty()
        if groups:
            self._add(groups)
        if self._place:
            self._go_back_to_place()
        if done:
            self._idle = 0
            self._steps = self._place = None
        self._window.show_status()
        return GLib.SOURCE_REMOVE if done else GLib.SOURCE_CONTINUE

    # --- the list

    def _empty(self):
        self._old = False
        self._rows, self._names, self._spots = [], {}, []
        self._buffer.begin_irreversible_action()
        self._buffer.set_text("")
        self._buffer.end_irreversible_action()

    def _add(self, groups):
        """Put these below what is there."""
        first = len(self._rows)
        titles = {note.id: note.title for note in self._window.open_notes}
        lines, looks = [], []  # looks has a tag, a row, and where it starts and ends
        for group in groups:
            row = first + len(lines)
            title = clean(titles.get(group.note) or group.path.name)
            place = clean(self._folder_of(group.path))
            lines.append(f"{title}  {place}" if place else title)
            looks.append((self._folder_tag, row, 0, len(title)))
            looks.append((self._closed_tag, row, len(title), len(lines[-1])))
            self._names[row] = group.note
            self._rows.append((group.note, group.path, None))
            for hit in group.hits:
                row = first + len(lines)
                lines.append(INDENT + hit.piece)
                looks += [
                    (self._match_tag, row, len(INDENT) + start, len(INDENT) + end)
                    for start, end, _ in hit.spans
                ]
                self._spots += [
                    (row, len(INDENT) + start, offset) for start, _, offset in hit.spans
                ]
                self._rows.append((group.note, group.path, hit.offset))
            self._hits += len(group.hits)

        buffer = self._buffer
        text = "\n".join(lines)
        buffer.begin_irreversible_action()
        buffer.insert(buffer.get_end_iter(), f"\n{text}" if first else text)
        buffer.end_irreversible_action()
        for tag, row, start, end in looks:
            buffer.apply_tag(tag, self._at(row, start), self._at(row, end))
        if not first:
            self._go_to(1)  # the first line that matches

    def _at(self, row, column):
        where = self._line_start(row)
        where.forward_chars(column)
        return where

    def _unsaved_rows(self):
        unsaved = {note.id for note in self._window.open_notes if note.modified}
        return {row for row, note in self._names.items() if note in unsaved}

    # --- moving around

    def _go_to(self, row):
        """Put the cursor on the first match in a line, or on a name."""
        columns = [column for spot, column, _ in self._spots if spot == row]
        start = 0 if row in self._names else len(INDENT)
        self._buffer.place_cursor(self._at(row, columns[0] if columns else start))
        self._scroll_to_cursor()

    def _go_back_to_place(self):
        """To the row where the last session left the cursor, if it is there by now. In
        a note that changed, to the closest one."""
        note, path, offset = self._place
        rows = [
            (abs((there or 0) - (offset or 0)), row)
            for row, (one, place, there) in enumerate(self._rows)
            if (there is None) == (offset is None)
            and ((note and one == note) or (path and place == path))
        ]
        if rows:
            self._place = None
            self._go_to(min(rows)[1])

    def _step_to_match(self, by):
        """n and N: to the next match, also in the same line, and around the end."""
        if not self._spots:
            return
        here = self._row(), self._cursor_column()
        places = [(row, column) for row, column, _ in self._spots]
        if by > 0:
            index = bisect_right(places, here) % len(places)
        else:
            index = bisect_left(places, here) - 1
        self._buffer.place_cursor(self._at(*places[index]))
        self._scroll_to_cursor()

    def _enter(self):
        """On a name, open the note and stay here. On a line, go to it in the note: to
        the match under the cursor, or the one before it."""
        if not self._rows:
            return True
        self._remember()
        row, column = self._row(), self._cursor_column()
        note, path, offset = self._rows[row]
        if offset is None:
            self._window.bring_up(note, path)
            return True
        for spot, start, there in self._spots:
            if spot == row and start <= column:
                offset = there
        self._window.show_match(note, path, offset)
        return True
