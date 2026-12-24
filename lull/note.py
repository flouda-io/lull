# SPDX-License-Identifier: GPL-3.0-or-later
"""An open note. Each has its own text, undo history, vim, cursor and scroll position,
which stay as they are while another note is in sight."""

import uuid

from gi.repository import Adw, Gtk, GtkSource

from lull.emoji import emoji_source
from lull.files import fingerprint
from lull.note_view import MARGIN, NoteView
from lull.preview import LivePreview
from lull.suggestions import Suggestions
from lull.text_changes import find_changes, moved
from lull.vim import Vim

TAB_WIDTH = 4  # in spaces, which is also what the Tab key types
TITLE_LENGTH = 60  # for a note without a name


class Note:
    """widget goes into the window. on_modified(note) is called when it gets its first
    unsaved change, and when it has none any more. on_edited(note) is called for every
    change that you make. vim_options are the arguments of Vim
    that are the same for every note. links has the sources for suggestions."""

    def __init__(
        self,
        looks,
        on_modified,
        on_edited,
        overlay,
        suggestion_list,
        links,
        vim_options,
    ):
        self.id = str(uuid.uuid4())  # also for a note without a name
        self.path = None
        self.on_disk = None  # the fingerprint of the file as we last read or wrote it
        self.seen = None  # that of the file when we last looked at it
        self.base = None  # the version this was made from, if not the current one
        self.asides = []  # each an Aside, the latest one first
        self.furthest = None  # an Aside with all edits, while some are undone
        self._on_modified = on_modified
        self._apart = False  # is the text not what the file has, whatever GTK says?
        self._filling = False  # is this text from a file, not from you?

        self.buffer = buffer = GtkSource.Buffer()
        buffer.set_highlight_syntax(False)
        buffer.set_highlight_matching_brackets(False)
        buffer.set_style_scheme(looks.scheme)
        self.view = view = NoteView(buffer=buffer)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        # All the spacing goes above lines. Any gap below a line with hidden text can
        # crash GTK when drawing or clicking there (GTK issue 8346, still in 4.24.2).
        view.set_pixels_above_lines(6)
        view.set_pixels_below_lines(0)
        view.set_pixels_inside_wrap(4)
        view.set_left_margin(MARGIN)
        view.set_right_margin(MARGIN)
        view.set_tab_width(TAB_WIDTH)
        view.set_indent_width(TAB_WIDTH)
        view.set_insert_spaces_instead_of_tabs(True)
        view.set_colors(looks.colors)

        self._column = Adw.ClampScrollable(child=view)
        self.widget = Gtk.ScrolledWindow(child=self._column)
        self.widget.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.widget.add_css_class("view")

        self.preview = LivePreview(
            view,
            looks.colors,
            looks.monospace,
            looks.highlight,
            lambda target: links.image_path(self, target),
        )
        view.preview = self.preview
        self.vim = Vim(
            view,
            set_raw_anchor=self.preview.set_raw_anchor,
            reveal=self.preview.reveal,
            colors=looks.matches,
            **vim_options,
        )
        self.suggestions = Suggestions(
            view,
            overlay,
            suggestion_list,
            lambda: self.vim.inserting,
            [*links.sources(self), emoji_source(self.preview.in_code)],
        )
        buffer.connect("modified-changed", lambda _: on_modified(self))
        buffer.connect("changed", lambda _: self._filling or on_edited(self))

    @property
    def modified(self):
        # Undoing everything does not always lead back to what is on disk.
        return self._apart or bool(self.asides) or self.buffer.get_modified()

    @property
    def blank(self):
        """Has it neither a name nor any text?"""
        return self.path is None and not self.buffer.get_char_count()

    @property
    def text(self):
        # True: include hidden characters. Leaving them out would lose text.
        return self.buffer.get_text(*self.buffer.get_bounds(), True)

    @property
    def title(self):
        """Its file name, or else how it starts."""
        if self.path:
            return self.path.name
        for line in self.text.splitlines():
            line = " ".join(line.strip("#>*- \t").split())
            if line:
                return line[:TITLE_LENGTH]
        return "new note"

    def fill(self, text, data):
        """Show what was read from disk. This can't be undone."""
        self.base, self.asides = None, []
        self._set_text(text)
        self.saved(data)

    def fill_unsaved(self, text, on_disk):
        """Show text from the last session. on_disk is the fingerprint of the file that
        it was started from."""
        self._set_text(text)
        self.on_disk = on_disk
        self.set_apart()

    def set_unwritten(self, base, asides):
        """What is known about text that was not written yet."""
        self.base, self.asides = base, list(asides)
        self._on_modified(self)

    def forget_versions(self):
        """Its history was deleted. The numbers start again, so those that are known here
        would mean other versions."""
        self.set_unwritten(None, [one._replace(base=None) for one in self.asides])

    def set_apart(self):
        """The text is not on disk, though nothing was changed here."""
        self._apart = True
        self._on_modified(self)

    def take(self, text, data):
        """Show a new version of the file. Undo brings the old one back."""
        self._change_to(text)
        self.base = None
        self.saved(data)

    def follow_file(self, correct, data):
        """The file has this content now, because Lull corrected something in it. The
        same is done to the text, which stays as unsaved as it was."""
        text = correct(self.text)
        unsaved = fingerprint(self.text.encode()) != self.on_disk
        self.asides = [one._replace(text=correct(one.text)) for one in self.asides]
        if unsaved:
            self._change_to(text)
            self.on_disk = self.seen = fingerprint(data)
            self.set_apart()
        else:
            self.take(text, data)

    def put(self, text, base, asides, undoable=True):
        """Show an earlier version, or text from asides, without writing it. Undo goes
        back too, or else it starts anew here."""
        if not undoable:
            self.buffer.begin_irreversible_action()
        changes = self._change_to(text)
        if not undoable:
            self.buffer.end_irreversible_action()
            self._apart = True  # GTK only counts what can be undone
        self.base, self.asides = base, asides
        if fingerprint(text.encode()) == self.on_disk:
            self._apart = False
            self.buffer.set_modified(False)
        self._on_modified(self)
        if changes:
            self.show_offset(changes[0][0])

    def _change_to(self, text):
        """Returns what was different."""
        changes = find_changes(self.text, text)
        cursor = moved(self.cursor_offset, changes)
        buffer = self.buffer
        selecting = buffer.get_has_selection()
        self._filling = True
        buffer.begin_user_action()
        # From the end, so that the earlier positions stay right.
        for start, end, new in reversed(changes):
            buffer.delete(*map(buffer.get_iter_at_offset, (start, end)))
            buffer.insert(buffer.get_iter_at_offset(start), new)
        buffer.end_user_action()
        self._filling = False
        if not selecting:
            buffer.place_cursor(buffer.get_iter_at_offset(cursor))
        return changes

    def saved(self, data):
        """The text is the same as the file now, which has this content."""
        self.on_disk = self.seen = fingerprint(data)
        self._apart = False
        self.buffer.set_modified(False)
        self._on_modified(self)  # GTK did not know about restored text

    def _set_text(self, text):
        self._filling = True
        self.buffer.begin_irreversible_action()
        self.buffer.set_text(text)
        self.buffer.end_irreversible_action()
        self._filling = False
        self.buffer.place_cursor(self.buffer.get_start_iter())

    def set_mode(self, mode):
        self.view.set_editable(mode != "read-only")
        self.preview.set_mode(mode)

    def set_width(self, width):
        self._column.set_maximum_size(width)
        # Otherwise it already gets narrower before the window is too small for it.
        self._column.set_tightening_threshold(width)

    def leave(self):
        """Before another note comes into sight."""
        self.suggestions.close()
        self.vim.leave()

    # --- the cursor

    @property
    def cursor_offset(self):
        insert = self.buffer.get_insert()
        return self.buffer.get_iter_at_mark(insert).get_offset()

    def show_offset(self, offset):
        self.buffer.place_cursor(self.buffer.get_iter_at_offset(offset))

        def scroll():
            self.preview.flush()
            self.view.scroll_to_mark(self.buffer.get_insert(), 0, True, 0, 0.2)

        self.view.when_sized(scroll)
