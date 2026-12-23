# SPDX-License-Identifier: GPL-3.0-or-later
"""An open note. Each has its own text, undo history, vim, cursor and scroll position,
which stay as they are while another note is in sight."""

import re
import uuid

from gi.repository import Adw, Gtk, GtkSource

from lull.note_view import MARGIN, NoteView
from lull.preview import LivePreview
from lull.suggestions import Source, Suggestion, Suggestions
from lull.vim import Vim

TAB_WIDTH = 4  # in spaces, which is also what the Tab key types
TITLE_LENGTH = 60  # for a note without a name

# A link to a heading that is being typed: [text](#head
HEADING_LINK = re.compile(r"\]\(#(?P<typed>[^()]+)$")
REST_OF_LINK = re.compile(r"[^()\s]*\)")


class Note:
    """widget goes into the window. on_modified(note) is called when it gets its first
    unsaved change, and when it has none any more. vim_options are the arguments of Vim
    that are the same for every note."""

    def __init__(self, looks, on_modified, overlay, suggestion_list, vim_options):
        self.id = str(uuid.uuid4())  # also for a note without a name
        self.path = None
        self.on_disk = None  # the file as we last read or wrote it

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
            [Source(HEADING_LINK, REST_OF_LINK, ")", self._suggest_headings)],
        )
        buffer.connect("modified-changed", lambda _: on_modified(self))

    @property
    def modified(self):
        return self.buffer.get_modified()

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
        self.on_disk = data
        self.buffer.begin_irreversible_action()
        self.buffer.set_text(text)
        self.buffer.end_irreversible_action()
        self.buffer.set_modified(False)
        self.buffer.place_cursor(self.buffer.get_start_iter())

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

    def _suggest_headings(self):
        return [Suggestion(*anchor) for anchor in self.preview.anchors()]
