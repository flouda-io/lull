# SPDX-License-Identifier: GPL-3.0-or-later
"""Styles markdown in the text itself and hides its marks away from the cursor.

The cursor's line, and every selected line, always shows its raw text. So vim
never edits text you can't see. This also avoids a GtkSourceView trap: pasting
over a visual selection drops hidden characters from the text it replaces.
"""

import re
from bisect import bisect_right
from typing import NamedTuple

from gi.repository import Gdk, GLib, Pango

from lull.colors import faded
from lull.images import ImageLayout, Placed
from lull.list_layout import ListLayout
from lull.markdown_spans import CALLOUTS, DEEPEST_QUOTE, Span, parse
from lull.note_view import MARGIN, QUOTE_INDENT
from lull.table_layout import TableLayout

HEADING_SCALES = {"h1": 1.6, "h2": 1.4, "h3": 1.25, "h4": 1.15, "h5": 1.05, "h6": 1.0}

# Syntax that looks different on the cursor's line, and its look elsewhere.
SIGNS = {
    "mark": "hidden",
    "bullet": "clear",
    "todo": "clear",
    "done": "clear",
    "dropped": "clear",
    "rule": "clear",
    "renumbered": "clear",
    "pipe": "clear",
    "fence": "clear",  # not hidden, or nothing would be left on the line
}


# Those that the view draws nothing for.
NOT_DRAWN = {"pipe", "fence"}


class Decorations(NamedTuple):
    """What the view draws on one line. Positions are offsets in the whole text."""

    quotes: tuple[str, ...] = ()  # the color of each bar
    sign: tuple[str, int] | None = None  # which one, and where
    number: tuple[str, int] | None = None  # the text to draw, and where
    guides: tuple[int, ...] = ()  # the list signs to draw a line below
    current: bool = False
    columns: tuple[float, ...] = ()  # where lines between table columns go
    table_width: float | None = None
    row_line: bool = False  # a line between this table row and the one above
    cells: tuple = ()  # the Cells of a table row that is not shown as text
    image: Placed | None = None  # above the text of the line
    code: bool = False  # part of a code block, also if the line is empty


class LivePreview:
    """find_image(target) says which file the address of an image means, or None."""

    def __init__(self, view, colors, monospace, highlight, find_image):
        self._view = view
        self._highlight = highlight
        self._buffer = buffer = view.get_buffer()
        self.mode = "live"  # or "read-only" or "source"
        self.hide_marks = True
        self._revealed = False

        # What each markdown object looks like. Later ones win over earlier ones.
        text = colors["text"]
        styles = {
            **{
                f"quote{depth}": {
                    "foreground_rgba": faded(text, 0.75),
                    "left_margin": MARGIN + depth * QUOTE_INDENT,
                }
                for depth in range(1, DEEPEST_QUOTE + 1)
            },
            **{
                f"callout_{kind}": {
                    "weight": Pango.Weight.BOLD,
                    "foreground_rgba": colors[kind],
                }
                for kind in CALLOUTS
            },
            "code_block": {"family": monospace},  # the view draws its background
            "table": {"family": monospace},
            "table_head": {"weight": Pango.Weight.BOLD},
            # Before headings, so that bold text in one keeps the heading's color.
            "bold": {
                "weight": Pango.Weight.BOLD,
                "foreground_rgba": colors["bold"],
            },
            **{
                name: {
                    "scale": scale,
                    "weight": Pango.Weight.BOLD,
                    "foreground_rgba": colors[name],
                }
                for name, scale in HEADING_SCALES.items()
            },
            "italic": {"style": Pango.Style.ITALIC},
            "strike": {"strikethrough": True, "foreground_rgba": faded(text, 0.5)},
            "code": {"family": monospace, "foreground_rgba": colors["code"]},
            "link_text": {"foreground_rgba": colors["link"]},
            "number": {"foreground_rgba": colors["bullet"]},
            "dim": {"foreground_rgba": faded(text, 0.4)},
            "target": {"foreground_rgba": colors["target"]},
            # Keeps its room, because the view draws something there instead.
            # Not 0, because GTK draws text with an alpha of 0 as if it had none set.
            "clear": {"foreground_rgba": faded(text, 0.002)},
            "hidden": {"invisible": True},
        }
        self._tags = {
            name: buffer.create_tag(None, **style) for name, style in styles.items()
        }

        self._lists = ListLayout(view)
        self._tables = TableLayout(view, monospace, styles)
        self._images = ImageLayout(view, find_image, self.lay_out_images)

        self._lines = []
        self._parsed = {}  # what parse() found last time, see there
        self._starts = [0]  # character offset where each line starts
        self._raw = (0, 0)  # first and last line shown raw
        self._in_use = True  # is the keyboard here?
        self._raw_shown = True  # and was it at the last update?
        self._raw_anchor = None  # where a visual block starts, if there is one
        self._last_cursor = 0
        self._text_changed = True
        self._idle = 0

        # Marks, because they move along with edits. True: stays put when text is
        # inserted right at it. False: moves past that text.
        start = buffer.get_start_iter()
        self._dirty = None
        self._dirty_marks = (
            buffer.create_mark(None, start, True),
            buffer.create_mark(None, start, False),
        )
        self._raw_marks = (
            buffer.create_mark(None, start, True),
            buffer.create_mark(None, start, False),
        )

        self._on_clock = None  # the frame clock and the handler on it
        view.connect("realize", self._on_realize)
        view.connect("unrealize", self._on_unrealize)
        buffer.connect_after("insert-text", self._on_insert)
        buffer.connect_after("delete-range", self._on_delete)
        buffer.connect("changed", self._on_changed)
        buffer.connect("mark-set", self._on_mark_set)
        self._schedule()

    def set_mode(self, mode):
        """live shows the source on the cursor's line, and source shows nothing but
        plain text. read-only never shows any, except in a table row that is drawn."""
        self.mode = mode
        # With letters of equal width, so that tables line up in the source.
        self._view.set_monospace(mode == "source")
        self._show_everything_again()
        self._schedule()  # the cursor may be in hidden text now
        insert = self._buffer.get_insert()
        self._view.when_sized(lambda: self._view.scroll_mark_onscreen(insert))
        self._view.queue_draw()

    def set_hide_marks(self, hide):
        self.hide_marks = hide
        self._show_everything_again()

    def reveal(self, everything):
        """Hide nothing for a moment, for code that can't handle hidden text."""
        self._revealed = everything
        self._show_everything_again()

    def _show_everything_again(self):
        self.flush()
        self._tables.forget_plans(all_raw=self._revealed or not self.hide_marks)
        self._paint(0, len(self._lines) - 1)
        self._view.measure_again()

    def set_in_use(self, in_use):
        """While the keyboard is somewhere else, no line has to show its source. This
        waits for the next update, because lines that move would mislead a click."""
        if in_use != self._in_use:
            self._in_use = in_use
            self._schedule()

    def set_raw_anchor(self, mark):
        self._raw_anchor = mark
        self._schedule()

    def flush(self):
        """Do any waiting update now. Called before each key and each frame."""
        if self._idle:
            GLib.source_remove(self._idle)
            self._idle = 0
            self._update()

    # --- noticing changes

    def _on_insert(self, _buffer, end, text, length):
        inserted = len(text.encode()[:length].decode(errors="ignore"))
        self._touch(end.get_offset() - inserted, end.get_offset())

    def _on_delete(self, _buffer, start, _end):
        self._touch(start.get_offset(), start.get_offset())

    def _touch(self, first, last):
        if self._dirty:
            first = min(first, self._offset(self._dirty_marks[0]))
            last = max(last, self._offset(self._dirty_marks[1]))
        self._dirty = True
        self._place(self._dirty_marks, first, last)

    def _on_changed(self, _buffer):
        self._text_changed = True
        self._schedule()

    def _on_mark_set(self, buffer, _where, mark):
        if mark in (buffer.get_insert(), buffer.get_selection_bound()):
            self._schedule()

    def _schedule(self):
        if not self._idle:
            self._idle = GLib.idle_add(self._on_idle, priority=GLib.PRIORITY_HIGH_IDLE)
        # The idle call is usually first, but GTK sometimes draws a frame before it.
        # That frame would show new text with old bullets, so it must update too.
        clock = self._view.get_frame_clock()
        if clock:
            clock.request_phase(Gdk.FrameClockPhase.UPDATE)

    def _on_realize(self, view):
        clock = view.get_frame_clock()
        self._on_clock = clock, clock.connect("update", lambda _clock: self.flush())

    def _on_unrealize(self, _view):
        """The clock belongs to the window, and would keep a closed note alive."""
        if self._on_clock:
            clock, handler = self._on_clock
            clock.disconnect(handler)
            self._on_clock = None

    def _on_idle(self):
        self._idle = 0
        self._update()
        return GLib.SOURCE_REMOVE

    # --- updating

    def _update(self):
        repaint = self._reparse() if self._text_changed else None

        old_raw = self._lines_between(self._raw_marks)
        self._raw = self._lines_between(
            (
                self._buffer.get_insert(),
                self._raw_anchor or self._buffer.get_selection_bound(),
            )
        )
        first, last = self._raw
        if first < last and not self._raw_anchor:
            end = max(
                self._offset(self._buffer.get_insert()),
                self._offset(self._buffer.get_selection_bound()),
            )
            if end == self._starts[last]:
                self._raw = first, last - 1  # nothing on that line is selected
        self._place(
            self._raw_marks, self._starts[self._raw[0]], self._starts[self._raw[1]]
        )

        turned = self._raw_shown != self._in_use
        self._raw_shown = self._in_use
        if self._tables.crowded:
            self.lay_out()
        if repaint:
            self._paint(*repaint)
        if old_raw != self._raw or turned:
            for line in range(old_raw[0], old_raw[1] + 1):
                if not self._raw[0] <= line <= self._raw[1]:
                    self._paint_marks(line)
            for line in range(self._raw[0], self._raw[1] + 1):
                self._paint_marks(line)
            # Showing marks can push the cursor's line around.
            self._view.scroll_mark_onscreen(self._buffer.get_insert())
            # The highlighted line and list guides are drawn, so ask for a new frame.
            self._view.queue_draw()

        if self.mode == "read-only":
            self._skip_hidden()
        self._last_cursor = self._offset(self._buffer.get_insert())
        self._view.measure_again()

    def _skip_hidden(self):
        """Without raw lines, the cursor would seem stuck while it is in hidden
        text. So move it on to the next character that shows."""
        cursor = self._buffer.get_iter_at_mark(self._buffer.get_insert())
        hidden, line = self._tags["hidden"], cursor.get_line()
        if self._buffer.get_has_selection() or not cursor.has_tag(hidden):
            return
        forward = cursor.get_offset() >= self._last_cursor
        for ahead in (forward, not forward):
            where = cursor.copy()
            while where.has_tag(hidden) and where.get_line() == line:
                if not (where.forward_char() if ahead else where.backward_char()):
                    break
            shows = not where.has_tag(hidden) and not where.ends_line()
            if shows and where.get_line() == line:
                self._buffer.place_cursor(where)
                return

    def _reparse(self):
        """Parse the text again and return the first and last line to repaint."""
        start, end = self._buffer.get_bounds()
        old = self._lines
        # True: include hidden characters. Leaving them out would lose text.
        text = self._buffer.get_text(start, end, True)
        new = parse(text, self._highlight, self._parsed)

        shared = min(len(old), len(new))
        above = 0
        while above < shared and old[above] == new[above]:
            above += 1
        below = 0
        while below < shared - above and old[-1 - below] == new[-1 - below]:
            below += 1
        first, last = above, len(new) - 1 - below

        self._lines = new
        self._starts = [0]
        for line in new[:-1]:
            self._starts.append(self._starts[-1] + len(line.text) + 1)
        self._text_changed = False

        # An edit can leave equal text without its tags (think yyp), so the
        # edited lines are always repainted.
        if self._dirty:
            edited = self._lines_between(self._dirty_marks)
            first, last = min(first, edited[0]), max(last, edited[1])
            self._dirty = None
        self._tables.forget_plans()
        if first > last:
            return None
        # One cell can change the width of its whole column.
        last = min(last, len(new) - 1)
        if new[first].table:
            first -= new[first].table.lines_up
        while (
            last + 1 < len(new) and new[last + 1].table and new[last + 1].table.lines_up
        ):
            last += 1
        return first, last

    # --- painting

    def _paint(self, first, last):
        start = self._iter(self._starts[first])
        end = self._iter(self._starts[last] + len(self._lines[last].text) + 1)
        for tag in self._tags.values():
            self._buffer.remove_tag(tag, start, end)
        self._lists.clear(start, end)
        self._tables.clear(start, end)
        self._images.clear(start, end)
        if self.mode == "source":
            return
        for line in range(first, last + 1):
            found, raw = self._lines[line], self._shown_raw(line)
            for span in found.spans:
                kind = span.kind
                if kind in SIGNS:
                    raw_kind = "number" if kind == "renumbered" else "dim"
                    # Without columns, the lines between cells are needed.
                    loose = kind == "pipe" and not self._tables.fits(self._lines, line)
                    kind = raw_kind if raw or loose else SIGNS[kind]
                self._apply(kind, line, span)
            if not raw and self._images.place(found):
                # One letter stays, but can't be seen. It gives the line its height.
                first, end = found.image.start, found.image.end
                self._apply("clear", line, Span("clear", first, first + 1))
                self._apply("hidden", line, Span("hidden", first + 1, end))
            self._lay_out(line)

    def _lay_out(self, line):
        if self.mode == "source":
            return
        found, start = self._lines[line], self._starts[line]
        if found.item:
            self._lists.apply(found, start)
        if found.table:
            self._tables.apply(self._lines, line, start, self._shown_raw(line))
        if found.image:
            self._images.apply(found, start)

    def lay_out(self):
        """Measure everything again. The view calls this when the font changes."""
        self.flush()
        self._lists.forget()
        self._tables.forget()
        self._images.forget()
        for line in range(len(self._lines)):
            self._lay_out(line)

    def lay_out_tables(self):
        """Fit tables to the view's new width."""
        self.flush()
        self._tables.forget_plans()
        for line, found in enumerate(self._lines):
            if found.table:
                self._paint(line, line)

    def lay_out_images(self):
        """Fit images to the view's new size, or show other files."""
        self.flush()
        for line, found in enumerate(self._lines):
            if found.image:
                self._paint(line, line)
        self._view.measure_again()

    def check_images(self):
        """Their files, or the place of the note, may have changed."""
        if self._images.check():
            self.lay_out_images()

    def _paint_marks(self, line):
        if self._lines[line].image or any(
            span.kind in SIGNS for span in self._lines[line].spans
        ):
            self._paint(line, line)

    def _shown_raw(self, line):
        everything = self._revealed or not self.hide_marks
        here = self._raw_shown and self._raw[0] <= line <= self._raw[1]
        if everything:
            return True
        if self.mode == "read-only":
            # A row that is drawn has no text for the cursor to be in.
            table = self._lines[line].table
            return here and bool(table) and self._tables.draws(self._lines, line)
        return here

    def _apply(self, kind, line, span):
        if kind not in self._tags:
            # A color from a code block, such as "#ea6962".
            color = Gdk.RGBA()
            color.parse(kind)
            tag = self._buffer.create_tag(None, foreground_rgba=color)
            # Below everything else, so that a selection stays readable.
            tag.set_priority(self._tags["code_block"].get_priority() + 1)
            self._tags[kind] = tag
        start = self._starts[line]
        self._buffer.apply_tag(
            self._tags[kind],
            self._iter(start + span.start),
            self._iter(start + span.end),
        )

    # --- questions from the view and the window

    def decorations(self, offset):
        line = bisect_right(self._starts, offset) - 1
        if line >= len(self._lines):
            return Decorations()
        cursor = self._offset(self._buffer.get_insert())
        # Not while selecting: after V the cursor is really on the line below.
        selecting = self._buffer.get_has_selection()
        current = not selecting and line == bisect_right(self._starts, cursor) - 1
        if self.mode == "source":
            return Decorations(current=current)
        found, raw = self._lines[line], self._shown_raw(line)
        sign = number = None
        for span in self._lines[line].spans:
            if span.kind in NOT_DRAWN or SIGNS.get(span.kind) != "clear" or raw:
                continue  # nothing is drawn for it
            where = self._starts[line] + span.start
            if span.kind == "renumbered":
                number = found.number, where
            else:
                sign = span.kind, where
        guides = tuple(
            self._starts[line - guide.lines_up] + guide.column
            for guide in self._lines[line].guides
        )
        columns, table_width, row_line, cells = (), None, False, ()
        if found.table:
            columns, table_width = self._tables.lines(self._lines, line)
            row_line = self._tables.has_line_above(self._lines, line)
            if not raw and self._tables.draws(self._lines, line):
                cells = self._tables.cells(self._lines, line)
        if raw:
            columns = ()  # the source has its own
        bars = found.bars[:DEEPEST_QUOTE]
        code = any(span.kind == "code_block" for span in found.spans)
        return Decorations(
            bars,
            sign,
            number,
            guides,
            current,
            columns,
            table_width,
            row_line,
            cells,
            self._images.place(found),
            code,
        )

    def link_at_cursor(self):
        """The link under the cursor, or the only one on its line, or None."""
        self.flush()
        offset = self._offset(self._buffer.get_insert())
        line = bisect_right(self._starts, offset) - 1
        column = offset - self._starts[line]
        links = self._lines[line].links
        for link in links:
            if link.start <= column < link.end:
                return link
        return links[0] if len(links) == 1 else None

    def find_heading(self, anchor, text, after):
        """The offset of the heading that a link such as [text](#anchor) means.

        Many notes have anchors that no heading matches, so the link's text counts
        too. Of several matches the biggest heading wins, then the first one after
        the link, whose offset is after.
        """
        self.flush()
        headings = [
            (span.kind, start, _slug(line.text))
            for start, line in zip(self._starts, self._lines, strict=True)
            for span in line.spans
            if span.kind in HEADING_SCALES
        ]
        for wanted in (_slug(anchor), _slug(text)):
            found = [
                (kind, start < after, start)
                for kind, start, slug in headings
                if wanted and slug == wanted
            ]
            if found:
                return min(found)[-1]
        return None

    def anchors(self, but_here=False):
        """What links can point to, see below. but_here leaves out the heading that is
        being edited."""
        self.flush()
        lines = self._lines
        if but_here:
            here = self._cursor_line()
            lines = [*lines[:here], *lines[here + 1 :]]
        return anchors(lines)

    def in_code(self):
        """Is the cursor in code, where nothing is a link?"""
        self.flush()
        line = self._cursor_line()
        column = self._offset(self._buffer.get_insert()) - self._starts[line]
        return any(
            span.kind == "code_block"
            or (span.kind == "code" and span.start < column < span.end)
            for span in self._lines[line].spans
        )

    def _cursor_line(self):
        return bisect_right(self._starts, self._offset(self._buffer.get_insert())) - 1

    # --- positions

    def _iter(self, offset):
        return self._buffer.get_iter_at_offset(offset)

    def _offset(self, mark):
        return self._buffer.get_iter_at_mark(mark).get_offset()

    def _place(self, marks, first, last):
        self._buffer.move_mark(marks[0], self._iter(first))
        self._buffer.move_mark(marks[1], self._iter(last))

    def _lines_between(self, marks):
        first, last = sorted(self._offset(mark) for mark in marks)
        return (
            bisect_right(self._starts, first) - 1,
            bisect_right(self._starts, last) - 1,
        )


def anchors(lines):
    """The text and the anchor of each heading in what parse() returned."""
    found = {}
    for line in lines:
        slug = _slug(line.text)
        if slug and any(span.kind in HEADING_SCALES for span in line.spans):
            # Of several with the same anchor, a link can only reach one.
            found.setdefault(slug, _plain(line.text))
    return [(text, slug) for slug, text in found.items()]


def _slug(heading):
    """The anchor most markdown tools give a heading."""
    text = _without_links(heading)
    text = " ".join(text.strip("# \t").lower().split())
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def _plain(heading):
    """A heading's text as the preview shows it, without the markdown around it."""
    return re.sub(r"[*`]|~~", "", _without_links(heading)).strip("# \t")


def _without_links(text):
    return re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)  # keep a link's text
