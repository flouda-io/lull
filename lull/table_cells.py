# SPDX-License-Identifier: GPL-3.0-or-later
"""A table cell that the view draws itself. GTK can only wrap a line of text as a whole,
so a row with a cell that wraps between two others has to be drawn."""

import math

from gi.repository import GLib, Pango

from lull.colors import to_hex

ALIGNMENTS = {
    "left": Pango.Alignment.LEFT,
    "center": Pango.Alignment.CENTER,
    "right": Pango.Alignment.RIGHT,
}


class Cell:
    """x and y are where it goes, from the left edge of the row's text and from the top
    of its line."""

    def __init__(self, layout, columns, text, x, y, width, align):
        self.layout, self.x, self.y = layout, x, y
        self._columns = columns  # of its letters in the line, without hidden ones
        self._bytes = [0]  # where each letter starts in the layout's text
        for letter in text:
            self._bytes.append(self._bytes[-1] + len(letter.encode()))
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_alignment(ALIGNMENTS[align])
        layout.set_width((math.ceil(width) + 1) * Pango.SCALE)

    @property
    def height(self):
        return self.layout.get_pixel_size()[1]

    def boxes(self, first, last):
        """Around the letters between two columns of the line: x, y, width and height."""
        boxes = []
        for column, index in zip(self._columns, self._bytes, strict=False):
            if not first <= column < last:
                continue
            place = self.layout.index_to_pos(index)
            x, y, width, height = (
                part / Pango.SCALE
                for part in (place.x, place.y, place.width, place.height)
            )
            x, y = self.x + x, self.y + y
            if boxes and boxes[-1][1] == y:
                left = boxes[-1][0]
                boxes[-1] = left, y, x + width - left, height
            else:
                boxes.append((x, y, width, height))
        return boxes


def markup(line, columns, styles):
    """The text at these columns of the line, for Pango. styles has what each kind of
    span looks like. The later ones win, as in the text itself."""
    pieces = []  # the names of the styles, and the text that has them
    order = list(styles)
    for column in columns:
        kinds = sorted(
            {
                span.kind
                for span in line.spans
                if span.kind in styles and span.start <= column < span.end
            },
            key=order.index,
        )
        if pieces and pieces[-1][0] == kinds:
            pieces[-1][1].append(line.text[column])
        else:
            pieces.append((kinds, [line.text[column]]))
    return "".join(
        _piece([styles[kind] for kind in kinds], "".join(text))
        for kinds, text in pieces
    )


def _piece(styles, text):
    looks = {}
    for style in styles:
        looks.update(style)
    attributes = ""
    if "weight" in looks:
        attributes += f' weight="{int(looks["weight"])}"'
    if looks.get("style") == Pango.Style.ITALIC:
        attributes += ' style="italic"'
    if looks.get("strikethrough"):
        attributes += ' strikethrough="true"'
    if "foreground_rgba" in looks:
        color = looks["foreground_rgba"]
        alpha = f"{round(color.alpha * 255):02x}"
        attributes += f' foreground="{to_hex(color)}{alpha}"'
    return f"<span{attributes}>{GLib.markup_escape_text(text, -1)}</span>"
