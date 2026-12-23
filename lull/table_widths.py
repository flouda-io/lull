# SPDX-License-Identifier: GPL-3.0-or-later
"""How wide each column of a table gets when there is not enough room for all of them."""

from functools import lru_cache


def fit(rows, space, room, least, columns):
    """rows has the cells of each row, and a cell is the widths of its words. The given
    columns may wrap, but get no narrower than least. The others keep their width.

    It wraps where that adds the fewest lines, so one long cell does not make its whole
    column wide. Returns the widths, or None if there is no room for them."""
    widths = [max(_wrap(cell, space)[1] for cell in column) for column in zip(*rows)]
    height = _height(rows, space, widths)
    while sum(widths) > room:
        best = None
        for column in columns:
            cells = [row[column] for row in rows]
            narrower = _narrower(cells, space, widths[column])
            if narrower is None or narrower < least:
                continue
            tried = [*widths[:column], narrower, *widths[column + 1 :]]
            new_height = _height(rows, space, tried)
            saved = widths[column] - narrower
            cost = (new_height - height) / saved, -saved
            if best is None or cost < best[0]:
                best = cost, tried, new_height
        if best is None:
            return None
        _, widths, height = best
    return widths


def _narrower(cells, space, width):
    """The next width at which the widest cells wrap once more, or None."""
    limit = width - 0.5
    if any(word > limit for cell in cells for word in cell):
        return None
    return max(_wrap(cell, space, limit)[1] for cell in cells)


def _height(rows, space, widths):
    """How many lines all rows have together."""
    return sum(
        max(
            _wrap(cell, space, width)[0]
            for cell, width in zip(row, widths, strict=True)
        )
        for row in rows
    )


@lru_cache(maxsize=20_000)
def _wrap(words, space, limit=float("inf")):
    """The number of lines, and how wide the widest one is."""
    lines, widest, here = 1, 0, 0
    for word in words:
        if here and here + space + word > limit + 0.01:
            lines += 1
            here = word
        else:
            here += word + (space if here else 0)
        widest = max(widest, here)
    return lines, widest
