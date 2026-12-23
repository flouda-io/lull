# SPDX-License-Identifier: GPL-3.0-or-later
"""Lines up the columns of tables, however they are written.

It stretches or squeezes what is between two cells: the | and the spaces around it.
A last column that is too wide wraps below itself.
"""

from typing import NamedTuple

from gi.repository import Pango

from lull.note_view import QUOTE_INDENT, ROW_SPACE
from lull.text_layout import TextLayout

LEAD = "| "  # the room before the first column
GAP = " | "  # the room between columns
SCALES = (1, 0.95, 0.9, 0.85, 0.8)  # a wide table may use slightly smaller text
# How many letters the last column needs before it may wrap:
COMFORTABLE = 24
NARROWEST = 10  # when nothing else helps
MANY_TAGS = 1500


class Plan(NamedTuple):
    scale: float
    starts: tuple[float, ...]  # of each column. Empty if the table can't line up.
    widths: tuple[float, ...]
    aligns: tuple[str, ...]  # "left", "center" or "right"


class TableLayout(TextLayout):
    def __init__(self, view, monospace):
        super().__init__(view)
        self._monospace = monospace
        self._plans = {}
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
        self._plans = {}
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

        if self.has_line_above(lines, index):
            tag = self._tag("row", pixels_above_lines=ROW_SPACE)
            self._apply(tag, offset, offset + len(line.text) + 1)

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
                self._space_out(offset + position, len(between), extra, at_line_start)
                x = target
            else:
                x += self._width(between, scale)
            x, position = x + width, end

        hang = round(before + plan.starts[-1])
        tag = self._tag("hang", hang, indent=-hang)
        self._apply(tag, offset, offset + len(line.text) + 1)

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

        plans = [self._measure(rows, count, aligns, scale) for scale in SCALES]
        normal = plans[0]
        # Wrapping at the normal size comes first, so that tables look alike.
        if room - normal.starts[-1] >= min(
            normal.widths[-1], self._letters(COMFORTABLE)
        ):
            return _wrapped(normal, room)
        for plan in plans:
            if plan.starts[-1] + plan.widths[-1] <= room:
                return plan
        for plan in plans:
            if room - plan.starts[-1] >= self._letters(NARROWEST) * plan.scale:
                return _wrapped(plan, room)
        return Plan(1, (), (), aligns)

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

    def _measure(self, rows, count, aligns, scale):
        widths = [0.0] * count
        for line in rows:
            for column, (start, end) in enumerate(line.table.cells):
                width = self._width(_shown(line, start, end, self._all_raw), scale)
                widths[column] = max(widths[column], width)
        starts = [self._width(LEAD, scale)]
        for width in widths[:-1]:
            starts.append(starts[-1] + width + self._width(GAP, scale))
        return Plan(scale, tuple(starts), tuple(widths), aligns)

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
            layout = self._view.create_pango_layout(text)
            font = self._view.get_pango_context().get_font_description().copy()
            font.set_family(self._monospace)
            if font.get_size_is_absolute():
                font.set_absolute_size(font.get_size() * scale)
            else:
                font.set_size(round(font.get_size() * scale))
            layout.set_font_description(font)
            self._widths[key] = layout.get_size()[0] / Pango.SCALE
        return self._widths[key]


def _wrapped(plan, room):
    """The same plan, with a last column that ends where the room ends."""
    last = min(plan.widths[-1], room - plan.starts[-1])
    return plan._replace(widths=(*plan.widths[:-1], last))


def _shown(line, start, end, raw):
    """The part of a line's text that is on the screen."""
    if raw:
        return line.text[start:end]
    hidden = set()
    for span in line.spans:
        if span.kind == "mark":
            hidden.update(range(span.start, span.end))
    return "".join(line.text[i] for i in range(start, end) if i not in hidden)
