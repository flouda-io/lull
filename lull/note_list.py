# SPDX-License-Identifier: GPL-3.0-or-later
"""What the panel's lists of notes share: a line for each, Enter to go there, and dd to
take it off."""

from gi.repository import Gdk

from lull.list_tab import ListTab


class NoteList(ListTab):
    """A tab has the items of the lines, and says what they are with _find_items(),
    _note(item), _path(item), _go_to(item) and _take_off(items). window has say,
    show_status, note, folder, and what ListTab._read_only_vim needs."""

    refusal = ""  # what to say about a key that would edit the list

    def __init__(self, window, looks, suggestion_list):
        super().__init__(window, looks)
        self._items = []  # in the order of the lines
        self._half = False  # was the last key a d that waits for another?
        view = self.view
        view.set_editable(False)
        view.unsaved_rows = self._unsaved_rows
        self._vim = self._read_only_vim(
            looks, suggestion_list, follow=self._enter, refusal=self.refusal
        )

    @property
    def status(self):
        text, remark = super().status
        return text, "d" if self._half else remark

    @property
    def ready(self):
        return super().ready and not self._half

    def show(self):
        items = self._find_items()
        current = [item for item in items if self._note(item) is self._window.note]
        self._list(items, current[0] if current else None)

    def refresh(self):
        """While the list is in sight, notes keep their place in it."""
        items = self._find_items()
        stay = [item for item in self._items if item in items]
        self._list([item for item in items if item not in stay] + stay, self._here())

    def handle_key(self, keyval, state):
        """Must see every key first, like Vim's."""
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        code = Gdk.keyval_to_unicode(keyval)
        char = chr(code) if code else ""
        if self._take_answer(char, ctrl):
            return True
        if not char:
            return self._vim.handle_key(keyval, state)
        half, self._half = self._half, False
        rows = self._selected_rows()
        if char == "d" and rows and self._vim.ready and not ctrl:
            self._vim.leave()  # visual mode
            self._take_off(self._items[rows.start : rows.stop])
            return True
        normal = self._vim.ready and self._vim.status[0] == "normal"
        if char == "d" and normal and not ctrl:
            if half and self._items:
                self._take_off([self._here()])
            else:
                self._half = not half
            self._window.show_status()
            return True
        if half:
            self._window.show_status()
        return self._vim.handle_key(keyval, state)

    # --- the list

    def _here(self):
        """What the cursor is on, or None if the list is empty."""
        return self._items[self._row()] if self._items else None

    def _title(self, item):
        note = self._note(item)
        return note.title if note else self._path(item).name

    def _list(self, items, here):
        """Show these, with the cursor on one of them. If it is gone, stay close."""
        row = max(0, min(self._row(), len(items) - 1))
        if here in items:
            row = items.index(here)
        column = self._cursor_column() if here in self._items else 0
        self._items = list(items)  # a copy, because the window changes its own
        buffer = self._buffer
        parts = [(self._title(one), self._folder_of(self._path(one))) for one in items]
        texts = [f"{title}  {place}" if place else title for title, place in parts]
        texts = [text.replace("\n", " ") for text in texts]  # one line for each
        text = "\n".join(texts)
        if text != "\n".join(self._texts()):
            buffer.begin_irreversible_action()
            buffer.set_text(text)
            buffer.end_irreversible_action()
        for tag in (self._current_tag, self._closed_tag):
            buffer.remove_tag(tag, *buffer.get_bounds())
        for line, (title, _) in enumerate(parts):
            start, end = self._line_start(line), self._line_end(line)
            middle = start.copy()
            middle.forward_chars(len(title))
            note = self._note(items[line])
            if note and note is self._window.note:
                buffer.apply_tag(self._current_tag, start, middle)
            buffer.apply_tag(self._closed_tag, middle if note else start, end)
        where = self._line_start(row)
        if items:
            where.forward_chars(min(column, max(0, len(texts[row]) - 1)))
        buffer.place_cursor(where)
        self._scroll_to_cursor()

    def _unsaved_rows(self):
        notes = enumerate(map(self._note, self._items))
        return {row for row, note in notes if note and note.modified}

    def _enter(self):
        if self._items:
            self._go_to(self._here())
        return True

    def _selected_rows(self):
        bounds = self._buffer.get_selection_bounds()
        if not bounds:
            return range(0)
        first, last = (where.get_line() for where in bounds)
        if last > first and bounds[1].starts_line():
            last -= 1  # V selects up to the start of the line below
        return range(first, last + 1)
