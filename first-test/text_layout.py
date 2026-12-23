# SPDX-License-Identifier: GPL-3.0-or-later
"""What list_layout.py and table_layout.py share: moving text without editing it."""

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

    def _space_out(self, offset, length, extra, at_line_start):
        """Add extra pixels to a piece of text, shared by all its characters."""
        # Each character gets half of its share on both sides, but Pango drops the
        # half at the very start of a line.
        shares = length - (0.5 if at_line_start else 0)
        spacing = round(extra / shares * Pango.SCALE)
        tag = self._tag("space", spacing, letter_spacing=spacing)
        self._apply(tag, offset, offset + length)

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
