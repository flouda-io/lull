# SPDX-License-Identifier: GPL-3.0-or-later
"""An open note. Each has its own text, undo history, vim, cursor and scroll position,
which stay as they are while another note is in sight."""

import uuid

from gi.repository import Adw, Gtk, GtkSource

from lull.files import fingerprint
from lull.note_view import MARGIN, NoteView
from lull.preview import LivePreview
from lull.suggestions import Suggestions
from lull.vim import Vim

TAB_WIDTH = 4  # in spaces, which is also what the Tab key types
TITLE_LENGTH = 60  # for a note without a name


class Note:
    """widget goes into the window. on_modified(note) is called when it gets its first
    unsaved change, and when it has none any more. vim_options are the arguments of Vim
    that are the same for every note. links has the sources for suggestions."""

    def __init__(
        self, looks, on_modified, overlay, suggestion_list, links, vim_options
    ):
        self.id = str(uuid.uuid4())  # also for a note without a name
        self.path = None
        self.on_disk = None  # the fingerprint of the file as we last read or wrote it
        self._on_modified = on_modified
        self._restored = False  # was it filled with text that is not on disk?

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

        self.preview = LivePreview(view, looks.colors, looks.monospace, looks.highlight)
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
            links.sources(self),
        )
        buffer.connect("modified-changed", lambda _: on_modified(self))

    @property
    def modified(self):
        # Undoing everything in a restored note does not lead back to what is on disk.
        return self._restored or self.buffer.get_modified()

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
        self._set_text(text)
        self.saved(data)

    def fill_unsaved(self, text, on_disk):
        """Show text from the last session. on_disk is the fingerprint of the file that
        it was started from."""
        self._set_text(text)
        self.on_disk = on_disk
        self._restored = True
        self._on_modified(self)

    def saved(self, data):
        """The text is the same as the file now, which has this content."""
        self.on_disk = fingerprint(data)
        self._restored = False
        self.buffer.set_modified(False)
        self._on_modified(self)  # GTK did not know about restored text

    def _set_text(self, text):
        self.buffer.begin_irreversible_action()
        self.buffer.set_text(text)
        self.buffer.end_irreversible_action()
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
