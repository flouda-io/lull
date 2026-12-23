# SPDX-License-Identifier: GPL-3.0-or-later
"""The small list that helps to finish what is being typed, such as a link.

It knows nothing about links itself. Each Source says where its suggestions belong
and what they are, so new kinds only need a new Source.
"""

import re
from collections.abc import Callable
from typing import NamedTuple

from gi.repository import Gdk, GLib, Graphene, Gtk, Pango

MOST = 8  # more than this is not calm, and typing on narrows it down
GAP = 4  # between the text and the list
TEXT_INDENT = 15  # from the list's edge to its text, see .suggestions in main.py
NEXT = (Gdk.KEY_Tab, Gdk.KEY_Down, Gdk.KEY_KP_Down)
PREVIOUS = (Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Up, Gdk.KEY_KP_Up)


class Suggestion(NamedTuple):
    label: str  # what the list shows
    text: str  # what gets typed


class Source(NamedTuple):
    before: re.Pattern  # has to match just before the cursor, with a group "typed"
    after: re.Pattern  # what to replace after the cursor, if it is there
    closing: str  # goes after the suggestion
    find: Callable[[], list[Suggestion]]


class _Open(NamedTuple):
    start: int  # the offsets that the chosen suggestion replaces
    end: int
    closing: str
    options: list[Suggestion]


class Suggestions:
    """is_inserting tells if text is being typed, so nothing pops up otherwise."""

    def __init__(self, view, overlay, is_inserting, sources):
        self._view = view
        self._buffer = view.get_buffer()
        self._overlay = overlay
        self._is_inserting = is_inserting
        self._sources = sources
        self._open = None
        self._chosen = 0
        self._typed = False  # has the text changed since the last update?
        self._idle = 0

        self._list = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            halign=Gtk.Align.START,
            valign=Gtk.Align.START,
            visible=False,
            can_target=False,
        )
        self._list.add_css_class("suggestions")
        self._list.add_css_class("note")  # the same text size
        self._rows = []
        for _ in range(MOST):
            row = Gtk.Label(
                xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=48
            )
            self._rows.append(row)
            self._list.append(row)
        overlay.add_overlay(self._list)

        self._buffer.connect("changed", self._on_changed)
        self._buffer.connect("mark-set", self._on_mark_set)
        view.get_vadjustment().connect("value-changed", self._on_scroll)

    def handle_key(self, keyval, state):
        """Must see keys before vim does. True means the key is used up."""
        self._flush()
        other = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK
        if self._open is None or state & other:
            return False
        shift = state & Gdk.ModifierType.SHIFT_MASK
        if keyval in PREVIOUS or (keyval == Gdk.KEY_Tab and shift):
            self._choose(self._chosen - 1)
        elif keyval in NEXT:
            self._choose(self._chosen + 1)
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._accept()
        else:
            if keyval == Gdk.KEY_Escape:
                self._close()
            return False
        return True

    # --- noticing changes

    def _on_changed(self, _buffer):
        self._typed = True
        self._schedule()

    def _on_mark_set(self, buffer, _where, mark):
        if self._open and mark == buffer.get_insert():
            self._schedule()

    def _on_scroll(self, _adjustment):
        if self._open:
            self._schedule()

    def _schedule(self):
        # After the preview's update, which can move the text, but before drawing.
        if not self._idle:
            priority = GLib.PRIORITY_HIGH_IDLE + 10
            self._idle = GLib.idle_add(self._on_idle, priority=priority)

    def _on_idle(self):
        self._idle = 0
        self._update()
        return GLib.SOURCE_REMOVE

    def _flush(self):
        if self._idle:
            GLib.source_remove(self._idle)
            self._idle = 0
            self._update()

    # --- the list

    def _update(self):
        typed, self._typed = self._typed, False
        if not typed and not self._open:
            return  # only typing opens the list, not moving around
        found = self._find() if self._is_inserting() else None
        if found is None:
            self._close()
            return
        same = self._open is not None and found.options == self._open.options
        self._open = found
        for i, row in enumerate(self._rows):
            row.set_visible(i < len(found.options))
            if i < len(found.options):
                row.set_label(found.options[i].label)
        self._choose(self._chosen if same else 0)
        self._list.set_visible(True)
        self._move()

    def _find(self):
        cursor = self._buffer.get_iter_at_mark(self._buffer.get_insert())
        start, end = cursor.copy(), cursor.copy()
        start.set_line_offset(0)
        if not end.ends_line():
            end.forward_to_line_end()
        before = self._buffer.get_text(start, cursor, True)
        after = self._buffer.get_text(cursor, end, True)
        for source in self._sources:
            place = source.before.search(before)
            if place is None:
                continue
            typed = place["typed"]
            rest = source.after.match(after)
            rest = rest[0] if rest else ""
            options = _best(source.find(), typed)
            finished = rest == source.closing and [typed] == [o.text for o in options]
            if options and not finished:
                offset = cursor.get_offset()
                return _Open(
                    offset - len(typed), offset + len(rest), source.closing, options
                )
        return None

    def _choose(self, index):
        self._chosen = index % len(self._open.options)
        for i, row in enumerate(self._rows):
            if i == self._chosen:
                row.add_css_class("chosen")
            else:
                row.remove_css_class("chosen")

    def _move(self):
        """Put the list below the text it completes, or above if there is no room."""
        where = self._buffer.get_iter_at_offset(self._open.start)
        place = self._view.get_iter_location(where)
        x, y = self._view.buffer_to_window_coords(
            Gtk.TextWindowType.WIDGET, place.x, place.y
        )
        _, point = self._view.compute_point(self._overlay, Graphene.Point().init(x, y))
        room = self._overlay.get_height()
        if not 0 <= point.y < room:
            self._close()  # scrolled out of sight
            return
        self._list.set_margin_start(0)  # margins count as part of the size
        self._list.set_margin_top(0)
        _, size = self._list.get_preferred_size()
        left = min(point.x - TEXT_INDENT, self._overlay.get_width() - size.width)
        top = point.y + place.height + GAP
        if top + size.height > room:
            top = point.y - size.height - GAP
        self._list.set_margin_start(max(0, round(left)))
        self._list.set_margin_top(max(0, round(top)))

    def _accept(self):
        start, end, closing, options = self._open
        text = options[self._chosen].text + closing
        self._close()
        self._buffer.begin_user_action()
        self._buffer.delete(*map(self._buffer.get_iter_at_offset, (start, end)))
        self._buffer.insert(self._buffer.get_iter_at_offset(start), text)
        self._buffer.end_user_action()
        self._buffer.place_cursor(self._buffer.get_iter_at_offset(start + len(text)))
        self._view.scroll_mark_onscreen(self._buffer.get_insert())

    def _close(self):
        self._open = None
        self._list.set_visible(False)


def _best(suggestions, typed):
    """Those that contain what was typed. Matches at the start come first."""
    typed = typed.lower()
    ranked = []
    for suggestion in suggestions:
        texts = [part.lower() for part in suggestion]
        if any(text.startswith(typed) for text in texts):
            rank = 0
        elif any(re.search(rf"\b{re.escape(typed)}", text) for text in texts):
            rank = 1
        elif any(typed in text for text in texts):
            rank = 2
        else:
            continue
        ranked.append((rank, suggestion))
    ranked.sort(key=lambda pair: pair[0])  # equal ones stay in the note's order
    return [suggestion for _, suggestion in ranked[:MOST]]
