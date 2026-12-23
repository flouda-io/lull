# SPDX-License-Identifier: GPL-3.0-or-later
"""Lights up yanked text for a moment. Only vim.py uses this."""

from gi.repository import GLib

DURATION = 250  # in milliseconds


class YankFlash:
    def __init__(self, buffer, colors):
        self._buffer = buffer
        self._tag = buffer.create_tag(None, **colors)
        self._timer = 0
        self._expecting = False
        buffer.connect("mark-set", self._on_mark_set)

    def expect(self, expecting):
        """The built-in vim is about to yank. It selects that text for an instant,
        which is the only way to learn what it was."""
        self._expecting = expecting

    def show(self, ranges):
        """ranges are pairs of offsets."""
        self._expecting = False
        self._clear()
        for start, end in ranges:
            self._buffer.apply_tag(self._tag, *map(self._iter, (start, end)))
        self._timer = GLib.timeout_add(DURATION, self._on_timeout)

    def show_selection(self):
        bounds = self._buffer.get_selection_bounds()
        if bounds:
            self.show([tuple(where.get_offset() for where in bounds)])

    def _on_mark_set(self, *_):
        if self._expecting:
            self.show_selection()

    def _on_timeout(self):
        self._timer = 0
        self._clear()
        return GLib.SOURCE_REMOVE

    def _clear(self):
        if self._timer:
            GLib.source_remove(self._timer)
            self._timer = 0
        self._buffer.remove_tag(self._tag, *self._buffer.get_bounds())

    def _iter(self, offset):
        return self._buffer.get_iter_at_offset(offset)
