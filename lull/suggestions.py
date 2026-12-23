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
    detail: str = ""  # a few words about it
    goes_on: bool = False  # is there more to type after it?


class SuggestionList:
    """The list itself. It does not know what it is for."""

    def __init__(self, overlay, at_bottom=False):
        self._options = []
        self._chosen = 0
        self._overlay = overlay
        self._box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            halign=Gtk.Align.START,
            valign=Gtk.Align.END if at_bottom else Gtk.Align.START,
            visible=False,
            can_target=False,
        )
        self._box.add_css_class("suggestions")
        if at_bottom:
            self._box.set_margin_start(GAP)
            self._box.set_margin_bottom(GAP)
        else:
            self._box.add_css_class("note")  # the same text size
        self._rows = []
        for _ in range(MOST):
            row = Gtk.Box(spacing=24)
            label = Gtk.Label(
                xalign=0, ellipsize=Pango.EllipsizeMode.END, max_width_chars=48
            )
            detail = Gtk.Label(hexpand=True, halign=Gtk.Align.END)
            detail.add_css_class("dim-label")
            row.append(label)
            row.append(detail)
            self._rows.append((row, label, detail))
            self._box.append(row)
        overlay.add_overlay(self._box)

    @property
    def chosen(self):
        """The chosen suggestion, or None while the list is hidden."""
        return self._options[self._chosen] if self._options else None

    def show(self, options):
        """Show these, or nothing if there are none."""
        same = options == self._options
        self._options = options
        for i, (row, label, detail) in enumerate(self._rows):
            row.set_visible(i < len(options))
            if i < len(options):
                label.set_label(options[i].label)
                detail.set_label(options[i].detail)
                detail.set_visible(bool(options[i].detail))
        self._box.set_visible(bool(options))
        if options:
            self._choose(self._chosen if same else 0)

    def hide(self):
        self.show([])

    def step(self, keyval, shift):
        """Tab and the arrows. True if the list used the key."""
        if not self._options:
            return False
        if keyval in PREVIOUS or (keyval == Gdk.KEY_Tab and shift):
            self._choose(self._chosen - 1)
        elif keyval in NEXT:
            self._choose(self._chosen + 1)
        else:
            return False
        return True

    def _choose(self, index):
        self._chosen = index % len(self._options)
        for i, (row, _, _) in enumerate(self._rows):
            if i == self._chosen:
                row.add_css_class("chosen")
            else:
                row.remove_css_class("chosen")

    def place(self, x, top, bottom):
        """Go below a piece of text, or above it if there is no room. Returns False
        if that text is out of sight."""
        room = self._overlay.get_height()
        if not 0 <= top < room:
            return False
        self._box.set_margin_start(0)  # margins count as part of the size
        self._box.set_margin_top(0)
        _, size = self._box.get_preferred_size()
        left = min(x - TEXT_INDENT, self._overlay.get_width() - size.width)
        place = bottom + GAP
        if place + size.height > room:
            place = top - size.height - GAP
        self._box.set_margin_start(max(0, round(left)))
        self._box.set_margin_top(max(0, round(place)))
        return True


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

    def __init__(self, view, overlay, suggestion_list, is_inserting, sources):
        self._view = view
        self._buffer = view.get_buffer()
        self._overlay = overlay
        self._is_inserting = is_inserting
        self._sources = sources
        self._list = suggestion_list
        self._open = None
        self._typed = False  # has the text changed since the last update?
        self._idle = 0

        self._buffer.connect("changed", self._on_changed)
        self._buffer.connect("mark-set", self._on_mark_set)
        view.get_vadjustment().connect("value-changed", self._on_scroll)

    def handle_key(self, keyval, state):
        """Must see keys before vim does. True means the key is used up."""
        self._flush()
        other = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK
        if self._open is None or state & other:
            return False
        if self._list.step(keyval, bool(state & Gdk.ModifierType.SHIFT_MASK)):
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._accept()
            return True
        if keyval == Gdk.KEY_Escape:
            self._close()
        return False

    def close(self):
        if self._open:
            self._close()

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
        self._open = found
        self._list.show(found.options)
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
            options = best(source.find(), typed)
            finished = rest == source.closing and [typed] == [o.text for o in options]
            if options and not finished:
                offset = cursor.get_offset()
                return _Open(
                    offset - len(typed), offset + len(rest), source.closing, options
                )
        return None

    def _move(self):
        """Put the list at the text it completes."""
        where = self._buffer.get_iter_at_offset(self._open.start)
        place = self._view.get_iter_location(where)
        x, y = self._view.buffer_to_window_coords(
            Gtk.TextWindowType.WIDGET, place.x, place.y
        )
        _, point = self._view.compute_point(self._overlay, Graphene.Point().init(x, y))
        if not self._list.place(point.x, point.y, point.y + place.height):
            self._close()  # scrolled out of sight

    def _accept(self):
        start, end, closing, _ = self._open
        text = self._list.chosen.text + closing
        self._close()
        self._buffer.begin_user_action()
        self._buffer.delete(*map(self._buffer.get_iter_at_offset, (start, end)))
        self._buffer.insert(self._buffer.get_iter_at_offset(start), text)
        self._buffer.end_user_action()
        self._buffer.place_cursor(self._buffer.get_iter_at_offset(start + len(text)))
        self._view.scroll_mark_onscreen(self._buffer.get_insert())

    def _close(self):
        if self._open:  # or the list may belong to another note
            self._open = None
            self._list.hide()


def best(suggestions, typed, texts=lambda one: (one.label, one.text), anywhere=True):
    """Those that match what was typed, the closest first. anywhere also finds it in
    the middle. texts says what to compare it with."""
    typed = typed.lower()
    ranked = []
    for suggestion in suggestions:
        found = [text.lower() for text in texts(suggestion)]
        if typed in found:
            rank = 0
        elif any(text.startswith(typed) for text in found):
            rank = 1
        elif not anywhere:
            continue
        elif any(re.search(rf"\b{re.escape(typed)}", text) for text in found):
            rank = 2
        elif any(typed in text for text in found):
            rank = 3
        else:
            continue
        ranked.append((rank, suggestion))
    ranked.sort(key=lambda pair: pair[0])  # equal ones stay in the given order
    return [suggestion for _, suggestion in ranked[:MOST]]
