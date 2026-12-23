# SPDX-License-Identifier: GPL-3.0-or-later
"""The panel's list of open notes, the one used last on top."""

from gi.repository import Gdk

from lull.list_tab import ListTab
from lull.suggestions import Suggestion, best
from lull.vim import Vim

COMMANDS = (
    Suggestion("q", "q", "close the panel"),
    Suggestion("wa", "wa", "save all notes"),
    Suggestion("new", "new", "start an empty note"),
    Suggestion("noh", "noh", "clear the search highlights"),
    Suggestion("qa", "qa", "close Lull"),
    Suggestion("wqa", "wqa", "save all notes and close Lull"),
    Suggestion("qa!", "qa!", "close Lull and drop all changes"),
)


class OpenNotes(ListTab):
    """window has say, show_status, open_notes, note, go_to_note, close_note, save_note,
    save_all, start_note, folder, close_panel, quit and quit_anyway."""

    name = "Open"

    def __init__(self, window, looks, suggestion_list):
        super().__init__(window, looks)
        self._notes = []  # in the order of the lines
        self._half = False  # was the last key a d that waits for another?
        view = self.view
        view.set_editable(False)
        view.unsaved_rows = self._unsaved_rows
        self._vim = Vim(
            view,
            {
                "q": lambda _: window.close_panel(),
                "q!": lambda _: window.close_panel(),
                "new": window.start_note,
                "wa": lambda _: window.save_all(),
                "wqa": lambda _: window.save_all() and window.quit(),
                "xa": lambda _: window.save_all() and window.quit(),
                "qa": lambda _: window.quit(),
                "qa!": lambda _: window.quit_anyway(),
            },
            window.show_status,
            set_raw_anchor=lambda _mark: None,
            colors=looks.matches,
            follow=self._enter,
            back=lambda: False,
            reveal=lambda _everything: None,
            refuse=lambda: window.say("not here: Enter goes to a note, dd closes it"),
            forward=lambda: False,
            suggestion_list=suggestion_list,
            complete=lambda typed: best(COMMANDS, typed, anywhere=False),
            mappings={"\\": window.close_panel},
        )

    @property
    def status(self):
        text, remark = super().status
        return text, "d" if self._half else remark

    @property
    def ready(self):
        return super().ready and not self._half

    def show(self):
        self._list(self._window.open_notes, self._window.note)

    def refresh(self):
        """While the list is in sight, notes keep their place in it."""
        notes = self._window.open_notes
        here = self._notes[self._row()] if self._notes else None
        stay = [note for note in self._notes if note in notes]
        self._list([note for note in notes if note not in stay] + stay, here)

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
            self._close([self._notes[row] for row in rows])
            return True
        normal = self._vim.ready and self._vim.status[0] == "normal"
        if char == "d" and normal and not ctrl:
            if half:
                self._close([self._notes[self._row()]])
            else:
                self._half = True
            self._window.show_status()
            return True
        if half:
            self._window.show_status()
        return self._vim.handle_key(keyval, state)

    # --- the list

    def _list(self, notes, here):
        """Show these, with the cursor on one of them. If it is gone, stay close."""
        row = notes.index(here) if here in notes else min(self._row(), len(notes) - 1)
        column = self._cursor_column() if here in self._notes else 0
        self._notes = list(notes)  # a copy, because the window changes its own
        buffer = self._buffer
        parts = [(note.title, self._place(note)) for note in notes]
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
            if notes[line] is self._window.note:
                buffer.apply_tag(self._current_tag, start, middle)
            buffer.apply_tag(self._closed_tag, middle, end)
        where = self._line_start(row)
        where.forward_chars(min(column, max(0, len(texts[row]) - 1)))
        buffer.place_cursor(where)
        self._scroll_to_cursor()

    def _place(self, note):
        """The folder a note is in, unless it is the one Lull was opened in."""
        root = self._window.folder
        if not note.path or note.path.parent == root:
            return ""
        folder = note.path.parent
        inside = root in folder.parents
        return str(folder.relative_to(root) if inside else folder)

    def _cursor_column(self):
        cursor = self._buffer.get_insert()
        return self._buffer.get_iter_at_mark(cursor).get_line_offset()

    def _unsaved_rows(self):
        return {row for row, note in enumerate(self._notes) if note.modified}

    def _enter(self):
        self._window.go_to_note(self._notes[self._row()])
        return True

    def _selected_rows(self):
        bounds = self._buffer.get_selection_bounds()
        if not bounds:
            return ()
        first, last = (where.get_line() for where in bounds)
        if last > first and bounds[1].starts_line():
            last -= 1  # V selects up to the start of the line below
        return range(first, last + 1)

    def _close(self, notes):
        """Close these, or none of them if the answer is to stay."""
        unsaved = [note for note in notes if note.modified]
        if not unsaved:
            self._close_now(notes)
            return
        answers = {"d": lambda: self._close_now(notes)}
        save = ""
        if all(note.path for note in unsaved):  # or else there is no name to save it as
            answers["w"] = lambda: self._save(unsaved) and self._close_now(notes)
            save = "w save, "
        if len(unsaved) == 1:
            who = f"{unsaved[0].title} has"
        else:
            who = f"{len(unsaved)} notes have"
        self._ask(f"{who} unsaved changes: {save}d drop, Esc stay", answers)

    def _save(self, notes):
        return all(self._window.save_note(note=note) for note in notes)

    def _close_now(self, notes):
        # The one in sight last, so that no other of these takes its place.
        for note in sorted(notes, key=lambda note: note is self._window.note):
            self._window.close_note(note, force=True)
