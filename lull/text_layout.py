# SPDX-License-Identifier: GPL-3.0-or-later
"""What list_layout.py and table_layout.py share: moving text without editing it."""

import re

from gi.repository import Pango


class TextLayout:
    def __init__(self, view):
        self._view = view
        self._buffer = view.get_buffer()
        self._tags = {}
        self._widths = {}

    def forget(self):
        """Start over, because the font changed."""
        table = self._buffer.get_tag_table()
        for tag in self._tags.values():
            table.remove(tag)
        self._tags = {}
        self._widths = {}

    def clear(self, start, end):
        for tag in self._tags.values():
            self._buffer.remove_tag(tag, start, end)

    def _space_out(self, offset, text, extra, at_line_start, spaces_width):
        """Add extra pixels to a piece of text, shared by all its characters. If extra
        is negative, its spaces shrink. spaces_width is what they take up together."""
        if extra < 0:
            self._squeeze(offset, text, extra, spaces_width)
            return
        length = len(text)
        # Each character gets half of its share on both sides, but Pango drops the
        # half at the very start of a line.
        shares = length - (0.5 if at_line_start else 0)
        spacing = round(extra / shares * Pango.SCALE)
        tag = self._tag("space", spacing, letter_spacing=spacing)
        self._apply(tag, offset, offset + length)

    def _squeeze(self, offset, text, extra, spaces_width):
        """GTK has no negative letter spacing, but spaces can have a smaller font."""
        if extra > -0.5 or not spaces_width:
            return
        scale = round(max(1 + extra / spaces_width, 0.05), 3)
        tag = self._tag("squeeze", scale, scale=scale)
        for found in re.finditer(" +", text):
            self._apply(tag, offset + found.start(), offset + found.end())

    def _tag(self, *key, **style):
        if key not in self._tags:
            self._tags[key] = self._buffer.create_tag(None, **style)
        return self._tags[key]

    def _apply(self, tag, start, end):
        self._buffer.apply_tag(
            tag,
            self._buffer.get_iter_at_offset(start),
            self._buffer.get_iter_at_offset(end),
        )
