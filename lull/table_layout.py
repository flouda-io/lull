# SPDX-License-Identifier: GPL-3.0-or-later
"""Lines up the columns of tables, however they are written.

It stretches or squeezes what is between two cells: the | and the spaces around it.
A last column that is too wide wraps below itself. A row where another cell has to wrap
can't be done with the text itself, so the view draws its cells, see table_cells.py.
"""

from typing import NamedTuple

from gi.repository import Pango

from lull.colors import faded
from lull.note_view import QUOTE_INDENT, ROW_SPACE
from lull.table_cells import Cell, markup
from lull.table_widths import fit
from lull.text_layout import TextLayout

LEAD = "| "  # the room before the first column
GAP = " | "  # the room between columns
SCALES = (1, 0.95, 0.9, 0.85, 0.8)  # a wide table may use slightly smaller text
# How many letters a column keeps when it wraps:
COMFORTABLE = 16
NARROWEST = 10  # when nothing else helps
MANY_TAGS = 1500


class Plan(NamedTuple):
    scale: float
    starts: tuple[float, ...]  # of each column. Empty if the table can't line up.
    widths: tuple[float, ...]
    aligns: tuple[str, ...]  # "left", "center" or "right"


class TableLayout(TextLayout):
    def __init__(self, view, monospace, styles):
        super().__init__(view)
        self._monospace = monospace
        self._styles = styles  # of each kind of span
        self._plans = {}
        self._cells = {}  # the drawn ones of each line
        self._all_raw = False

    @property
    def crowded(self):
        """Editing leaves unused tags behind. True when it is time to start over."""
        return len(self._tags) > MANY_TAGS

    def forget(self):
        super().forget()
        self.forget_plans()

    def forget_plans(self, all_raw=None):
        """Plan again, because the text or the window changed. all_raw says
        whether every line now shows its source."""
        self._plans, self._cells = {}, {}
        if all_raw is not None:
            self._all_raw = all_raw

    def fits(self, lines, index):
        return bool(self._plan(lines, index).starts)

    def apply(self, lines, index, offset, raw):
        """Lay out one row. offset is where its line starts in the text."""
        line, plan = lines[index], self._plan(lines, index)
        row, scale = line.table, plan.scale
        if scale != 1:
            tag = self._tag("scale", scale, scale=scale)
            self._apply(tag, offset, offset + len(line.text) + 1)
        if not plan.starts or not row.cells:
            return
        drawn = self.draws(lines, index)
        if drawn and not raw:
            self._make_room(lines, index, offset)
            return

        if self.has_line_above(lines, index):
            tag = self._tag("row", pixels_above_lines=ROW_SPACE)
            self._apply(tag, offset, offset + len(line.text) + 1)
        if drawn:
            return  # the source just wraps, and is not lined up

        before = self._width(_shown(line, 0, row.start, raw), scale)
        gap = self._width(GAP, scale)
        x, position = 0, row.start
        for column, (start, end) in enumerate(row.cells):
            width = self._width(_shown(line, start, end, raw), scale)
            room = max(plan.widths[column] - width, 0)
            share = {"center": 0.5, "right": 1}.get(plan.aligns[column], 0)
            target = plan.starts[column] + room * share
            if column:
                target = max(target, x + gap)  # source can be wider than its column
            between = line.text[position:start]
            if between and "\t" not in between:
                extra = target - x - self._width(between, scale)
                at_line_start = not column and not before
                spaces = self._width(" " * between.count(" "), scale)
                self._space_out(
                    offset + position, between, extra, at_line_start, spaces
                )
                x = target
            else:
                x += self._width(between, scale)
            x, position = x + width, end

        hang = round(before + plan.starts[-1])
        tag = self._tag("hang", hang, indent=-hang)
        self._apply(tag, offset, offset + len(line.text) + 1)

    # --- rows that are drawn

    def draws(self, lines, index):
        """Does a cell before the last one wrap? Then only the source is text."""
        line, plan = lines[index], self._plan(lines, index)
        if self._all_raw or not plan.starts:
            return False
        return any(
            self._width(_shown(line, start, end, False), plan.scale) > width + 0.5
            for (start, end), width in zip(
                line.table.cells, plan.widths[:-1], strict=False
            )
        )

    def cells(self, lines, index):
        """What the view draws on such a row."""
        if index not in self._cells:
            self._cells[index] = self._make_cells(lines, index)
        return self._cells[index]

    def _make_cells(self, lines, index):
        line, plan = lines[index], self._plan(lines, index)
        before = self._width(_shown(line, 0, line.table.start, False), plan.scale)
        above = self._above(lines, index)
        spacing = self._view.get_pixels_inside_wrap() * Pango.SCALE
        cells = []
        for column, (start, end) in enumerate(line.table.cells):
            shown = _shown_columns(line, start, end)
            layout = self._layout("", plan.scale)
            layout.set_markup(markup(line, shown, self._styles), -1)
            layout.set_spacing(spacing)
            text = "".join(line.text[i] for i in shown)
            x, width = before + plan.starts[column], plan.widths[column]
            cells.append(
                Cell(layout, shown, text, x, above, width, plan.aligns[column])
            )
        return tuple(cells)

    def _above(self, lines, index):
        if self.has_line_above(lines, index):
            return ROW_SPACE
        return self._view.get_pixels_above_lines()

    def _make_room(self, lines, index, offset):
        """Hide the text of a drawn row, and make its line as high as its cells."""
        line, plan = lines[index], self._plan(lines, index)
        one = self._layout("0", plan.scale).get_pixel_size()[1]
        highest = max(cell.height for cell in self.cells(lines, index))
        above = self._above(lines, index) + max(highest - one, 0)
        end = offset + len(line.text)
        tag = self._tag("above", above, pixels_above_lines=above)
        self._apply(tag, offset, end + 1)
        # One letter stays, but can't be seen. It gives the line its height.
        first = offset + line.table.start
        clear = faded(self._view.colors["text"], 0.002)
        self._apply(self._tag("clear", foreground_rgba=clear), first, first + 1)
        self._apply(self._tag("hidden", invisible=True), first + 1, end)

    # --- planning a whole table

    def _plan(self, lines, index):
        first = index - lines[index].table.lines_up
        if first not in self._plans:
            rows = []
            while (at := first + len(rows)) < len(lines):
                table = lines[at].table
                if table is None or table.lines_up != len(rows):
                    break
                rows.append(lines[at])
            self._plans[first] = self._make_plan(rows)
        return self._plans[first]

    def _make_plan(self, rows):
        count = max(len(line.table.cells) for line in rows)
        if not count:
            return Plan(1, (), (), ())
        aligns = next((line.table.aligns for line in rows if line.table.aligns), ())
        aligns = (*aligns, *["left"] * count)[:count]
        room = self._room(rows[0])
        # The source is always text, where only the last column can wrap.
        columns = (count - 1,) if self._all_raw else range(count)

        def wrapped(scale, letters, longest_word=None):
            gaps = self._width(LEAD, scale) + (count - 1) * self._width(GAP, scale)
            words = [self._words(line, count, scale, longest_word) for line in rows]
            space, least = self._width(" ", scale), self._letters(letters) * scale
            widths = fit(words, space, room - gaps, least, columns)
            return widths and self._place(widths, aligns, scale, room, rows)

        # Wrapping at the normal size comes first, so that tables look alike.
        plan = wrapped(1, COMFORTABLE)
        if plan:
            return plan
        for scale in SCALES:
            plan = self._place(
                self._natural(rows, count, scale), aligns, scale, room, rows
            )
            if plan.starts[-1] + plan.widths[-1] <= room:
                return plan
        for longest_word in (None, NARROWEST):  # the second time, break words too
            for scale in SCALES:
                plan = wrapped(scale, NARROWEST, longest_word)
                if plan:
                    return plan
        return Plan(1, (), (), aligns)

    def _words(self, line, count, scale, longest):
        """The widths of the words in each cell."""
        cells = []
        for start, end in line.table.cells:
            words = _shown(line, start, end, self._all_raw).split()
            if longest:
                words = [
                    word[i : i + longest]
                    for word in words
                    for i in range(0, len(word), longest)
                ]
            cells.append(tuple(self._width(word, scale) for word in words))
        return cells + [()] * (count - len(cells))

    def _letters(self, count):
        return self._width("0" * count, 1)

    def has_line_above(self, lines, index):
        """True between two rows. The first one has the header's line instead."""
        between_rows = lines[index].table.lines_up > 2
        return between_rows and not self._all_raw and self.fits(lines, index)

    def lines(self, lines, index):
        """Where the lines between columns go, and how wide the table is. Both
        start at the left edge of the row's text."""
        plan, line = self._plan(lines, index), lines[index]
        if not plan.starts:
            return (), None
        half = self._width(GAP, plan.scale) / 2
        before = self._width(_shown(line, 0, line.table.start, False), plan.scale)
        between = tuple(before + start - half for start in plan.starts[1:])
        return between, plan.starts[-1] + plan.widths[-1] + half

    def _natural(self, rows, count, scale):
        """How wide each column is if nothing wraps."""
        widths = [0.0] * count
        for line in rows:
            for column, (start, end) in enumerate(line.table.cells):
                width = self._width(_shown(line, start, end, self._all_raw), scale)
                widths[column] = max(widths[column], width)
        return widths

    def _place(self, widths, aligns, scale, room, rows):
        starts = [self._width(LEAD, scale)]
        for width in widths[:-1]:
            starts.append(starts[-1] + width + self._width(GAP, scale))
        # Text in the last column wraps where the room ends, not before.
        last = self._natural(rows, len(widths), scale)[-1]
        last = max(widths[-1], min(last, room - starts[-1]))
        return Plan(scale, tuple(starts), (*widths[:-1], last), aligns)

    def _room(self, line):
        view = self._view
        if view.get_width() <= 0:
            return 10_000  # no window yet. The view asks again once there is one.
        quotes = [s.kind for s in line.spans if s.kind.startswith("quote")]
        indent = int(quotes[0].removeprefix("quote")) * QUOTE_INDENT if quotes else 0
        before = self._width(_shown(line, 0, line.table.start, self._all_raw), 1)
        margins = view.get_left_margin() + view.get_right_margin()
        return view.get_width() - margins - indent - before - 1

    def _width(self, text, scale):
        key = (text, scale)
        if key not in self._widths:
            layout = self._layout(text, scale)
            self._widths[key] = layout.get_size()[0] / Pango.SCALE
        return self._widths[key]

    def _layout(self, text, scale):
        layout = self._view.create_pango_layout(text)
        font = self._view.get_pango_context().get_font_description().copy()
        font.set_family(self._monospace)
        if font.get_size_is_absolute():
            font.set_absolute_size(font.get_size() * scale)
        else:
            font.set_size(round(font.get_size() * scale))
        layout.set_font_description(font)
        return layout


def _shown(line, start, end, raw):
    """The part of a line's text that is on the screen."""
    if raw:
        return line.text[start:end]
    return "".join(line.text[i] for i in _shown_columns(line, start, end))


def _shown_columns(line, start, end):
    hidden = set()
    for span in line.spans:
        if span.kind == "mark":
            hidden.update(range(span.start, span.end))
    return [i for i in range(start, end) if i not in hidden]
