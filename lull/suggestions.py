# SPDX-License-Identifier: GPL-3.0-or-later
"""The small list that helps to finish what is being typed, such as a link.

It knows nothing about links itself. Each Source says where its suggestions belong
and what they are, so new kinds only need a new Source.
"""

import re
from collections.abc import Callable
from typing import NamedTuple

from gi.repository import Gdk, GLib, Graphene, Gtk, Pango

ROWS = 8  # more than this in sight is not calm, the rest is there by scrolling
TOUCHPAD_ROW = 30  # pixels of scrolling that move the list by one row
GAP = 4  # between the text and the list
TEXT_INDENT = 15  # from the list's edge to its text, see .suggestions in main.py
NEXT = (Gdk.KEY_Tab, Gdk.KEY_Down, Gdk.KEY_KP_Down)
PREVIOUS = (Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Up, Gdk.KEY_KP_Up)


class Suggestion(NamedTuple):
    label: str  # what the list shows
    text: str  # what gets typed
    detail: str = ""  # a few words about it
    goes_on: bool = False  # is there more to type after it?
    names: tuple[str, ...] = ()  # what else it can be found by


class SuggestionList:
    """The list itself. It does not know what it is for."""

    def __init__(self, overlay, at_bottom=False):
        self._options = []
        self._chosen = None  # its number in options
        self._top = 0  # the number of the first one in sight
        self._scrolled = 0  # by the mouse, less than a row
        self._place = None  # what place() was called with
        self._overlay = overlay
        self._box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            halign=Gtk.Align.START,
            valign=Gtk.Align.END if at_bottom else Gtk.Align.START,
            visible=False,
        )
        self._box.add_css_class("suggestions")
        if at_bottom:
            self._box.set_margin_start(GAP)
            self._box.set_margin_bottom(GAP)
        else:
            self._box.add_css_class("note")  # the same text size
        self._rows = []
        for _ in range(ROWS):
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
        wheel = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect("scroll", self._on_scroll)
        self._box.add_controller(wheel)
        overlay.add_overlay(self._box)

    @property
    def chosen(self):
        """The chosen suggestion, or None if there is none yet or the list is hidden."""
        return None if self._chosen is None else self._options[self._chosen]

    def show(self, options, choose=True):
        """Show these, or nothing if there are none. choose the first one, or leave that
        to the keys."""
        if options != self._options:
            self._options = options
            self._chosen = 0 if options and choose else None
            self._top = 0
            self._place = None
            self._box.set_size_request(-1, -1)
        self._box.set_visible(bool(options))
        if options:
            self._draw()

    def hide(self):
        self.show([])

    def step(self, keyval, shift):
        """Tab and the arrows. True if the list used the key."""
        if not self._options:
            return False
        if keyval in PREVIOUS or (keyval == Gdk.KEY_Tab and shift):
            self._choose(-1 if self._chosen is None else self._chosen - 1)
        elif keyval in NEXT:
            self._choose(0 if self._chosen is None else self._chosen + 1)
        else:
            return False
        return True

    def _choose(self, index):
        self._chosen = index % len(self._options)
        # Scroll only as far as it takes to see it.
        self._top = max(self._chosen - ROWS + 1, min(self._top, self._chosen))
        self._draw()

    def _on_scroll(self, controller, _dx, dy):
        """The mouse wheel. The chosen one stays in sight."""
        if controller.get_unit() == Gdk.ScrollUnit.SURFACE:
            dy /= TOUCHPAD_ROW
        self._scrolled += dy
        rows = int(self._scrolled)  # a touchpad sends parts of a row
        self._scrolled -= rows
        if rows and self._options:
            last = max(0, len(self._options) - ROWS)
            self._top = max(0, min(self._top + rows, last))
            if self._chosen is not None:
                lowest = self._top + ROWS - 1
                self._chosen = max(self._top, min(self._chosen, lowest))
            self._draw()
        return True

    def _draw(self):
        """Fill the rows with the part of the list that is in sight."""
        for i, (row, label, detail) in enumerate(self._rows, self._top):
            row.set_visible(i < len(self._options))
            if i < len(self._options):
                label.set_label(self._options[i].label)
                detail.set_label(self._options[i].detail)
                detail.set_visible(bool(self._options[i].detail))
            if i == self._chosen:
                row.add_css_class("chosen")
            else:
                row.remove_css_class("chosen")
        # Scrolling can make it wider for a long name, but never narrower again, or it
        # would keep changing.
        _, size = self._box.get_preferred_size()
        width = size.width - self._box.get_margin_start()
        self._box.set_size_request(min(width, self._overlay.get_width()), -1)
        if self._place:
            self.place(*self._place)

    def place(self, x, top, bottom):
        """Go below a piece of text, or above it if there is no room. Returns False
        if that text is out of sight."""
        self._place = x, top, bottom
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
    find: Callable[[re.Match], list[Suggestion]]  # gets the match of before
    goes_on: str = ""  # typing this takes the suggestion too, and goes on after it
    matched: bool = False  # does find only give what matches, the closest first?


class _Open(NamedTuple):
    start: int  # the offsets that the chosen suggestion replaces
    end: int
    closing: str
    options: list[Suggestion]
    goes_on: str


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
        code = Gdk.keyval_to_unicode(keyval)
        typed = self._open.start < self._cursor().get_offset()
        if typed and code and chr(code) == self._open.goes_on:
            self._accept(chr(code))
            return True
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
        cursor = self._cursor()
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
            options = source.find(place)
            if not source.matched:
                options = best(options, typed)
            finished = rest == source.closing and [typed] == [o.text for o in options]
            if options and not finished:
                offset = cursor.get_offset()
                more = after[len(rest) :].startswith("#")  # a heading stays there
                return _Open(
                    offset - len(typed),
                    offset + len(rest),
                    "" if more else source.closing,
                    options,
                    "" if more else source.goes_on,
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

    def _cursor(self):
        return self._buffer.get_iter_at_mark(self._buffer.get_insert())

    def _accept(self, more=""):
        """more goes after the suggestion, and the cursor stays before what closes it."""
        start, end, closing, *_ = self._open
        text = self._list.chosen.text + more + closing
        cursor = start + len(text) - (len(closing) if more else 0)
        self._close()
        self._buffer.begin_user_action()
        self._buffer.delete(*map(self._buffer.get_iter_at_offset, (start, end)))
        self._buffer.insert(self._buffer.get_iter_at_offset(start), text)
        self._buffer.end_user_action()
        self._buffer.place_cursor(self._buffer.get_iter_at_offset(cursor))
        self._typed = bool(more)  # it is complete, so nothing more to suggest
        self._view.scroll_mark_onscreen(self._buffer.get_insert())

    def _close(self):
        if self._open:  # or the list may belong to another note
            self._open = None
            self._list.hide()


def best(
    suggestions,
    typed,
    texts=lambda one: (one.label, one.text, *one.names),
    anywhere=True,
):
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
    return [suggestion for _, suggestion in ranked]
