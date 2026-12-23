# SPDX-License-Identifier: GPL-3.0-or-later
"""Lines up lists, whatever signs and spaces they are written with.

Letters differ in width, so "1. " and "2. " end at different places. This measures
each sign and stretches or squeezes the spaces around it. The text stays as it is.
"""

from gi.repository import Pango

from lull.text_layout import TextLayout

# Compared to the font's size:
LEVEL = 1.9  # how far a nested list moves to the right
SIGN = 1.7  # from the start of a sign to the start of its text
LEAST_GAP = 0.3  # after a sign too wide for that, such as 1000.


class ListLayout(TextLayout):
    def apply(self, line, offset):
        """Lay out one list item. offset is where its line starts in the text."""
        text, item = line.text, line.item
        size = self._font_size()
        level = round(LEVEL * size)
        sign = self._width(text[item.sign : item.sign_end])
        # The wider one counts, so the text stays put when the source shows.
        widest = max(sign, self._width(line.number or ""))
        sign_room = round(max(SIGN * size, widest + LEAST_GAP * size))
        self._stretch(offset, text, item.sign_end, item.text, sign_room - sign)

        before = text[: item.sign]
        if before.strip():
            return  # inside a quote, which has its own margin
        depth = len(line.guides)
        self._stretch(offset, text, 0, item.sign, depth * level)
        # Later rows of a long item start below its text, not below its sign.
        hang = depth * level + sign_room
        tag = self._tag("item", hang, level, indent=-hang, tabs=_tab_stops(level))
        end = offset + len(text) + 1
        self._apply(tag, offset, end)

    def _stretch(self, offset, text, start, end, width):
        """Make the spaces from start to end take up this many pixels."""
        spaces = text[start:end]
        if not spaces or spaces.strip(" "):
            return  # tabs follow the tab stops instead
        extra = width - self._width(spaces)
        self._space_out(offset + start, len(spaces), extra, at_line_start=start == 0)

    def _font_size(self):
        """In pixels."""
        if "size" not in self._widths:
            layout = self._view.create_pango_layout("x")
            # A line of text is about 1.2 times as high as its font's size.
            self._widths["size"] = layout.get_pixel_size()[1] / 1.2
        return self._widths["size"]

    def _width(self, text):
        # Exactly the text we show: fonts move some neighbors closer together, so
        # measuring "1." twice in a row would not give twice its width.
        key = ("width", text)
        if key not in self._widths:
            layout = self._view.create_pango_layout(text)
            self._widths[key] = layout.get_size()[0] / Pango.SCALE
        return self._widths[key]


def _tab_stops(level):
    stops = Pango.TabArray.new(8, True)
    for i in range(8):
        stops.set_tab(i, Pango.TabAlign.LEFT, level * (i + 1))
    return stops
