# SPDX-License-Identifier: GPL-3.0-or-later
"""The panel's tree of the versions of a note, the latest one on top. The note shows the
one that the cursor is on, for as long as the keyboard is in here."""

import time
from typing import NamedTuple

from gi.repository import GLib, Gsk, Gtk

from lull.colors import faded
from lull.files import fingerprint
from lull.list_tab import ListTab, ListView
from lull.note_view import MARGIN, fill
from lull.suggestions import Suggestion
from lull.version_tree import Aside, age, lay_out
from lull.versions import Version

LANE_WIDTH = 14
SOON = 300  # milliseconds after the last change


class _Row(NamedTuple):
    """Either a version, or text that was not written yet."""

    version: Version | None
    aside: Aside | None = None


class HistoryTab(ListTab):
    """window has say, show_status, note, note_history, peek, refuse_edit, save_note, and what
    ListTab._read_only_vim needs."""

    name = "History"

    def __init__(self, window, looks, suggestion_list):
        super().__init__(window, looks)
        self._note = None  # the one that this is about
        self._versions = None
        self._rows = []
        self._here = None  # the row with the text that the note has
        self._in_use = False  # is the keyboard in here?
        self._shown = None  # the row that the note shows instead of its own text
        self._timer = self._idle = 0
        self.view.set_editable(False)
        self.view.unsaved_rows = lambda: ()
        self._buffer.connect("notify::cursor-position", self._on_cursor)
        self._vim = self._read_only_vim(
            looks,
            suggestion_list,
            follow=self._enter,
            refusal="not here: Enter puts this version in the note",
            commands={"w": window.save_note},
            suggested=(Suggestion("w", "w", "save the note"),),
        )

    def _new_view(self, buffer):
        return _TreeView(buffer=buffer)

    def show(self):
        self._load(None)

    def refresh(self):
        """Stay on the same version, unless this is another note now."""
        stay = self._rows and self._note is self._window.note
        self._load(self._rows[self._row()] if stay else None)

    def refresh_soon(self):
        """The note is being edited."""
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(SOON, self._on_time)

    def _on_time(self):
        self._timer = 0
        self.refresh()
        return GLib.SOURCE_REMOVE

    def handle_key(self, keyval, state):
        return self._vim.handle_key(keyval, state)

    # --- the list

    def _load(self, stay):
        """Read the versions again. stay is the row for the cursor, or None for the one
        that the note has."""
        note = self._note = self._window.note
        self._versions, tree = self._window.note_history()
        versions = list(reversed(tree.versions))
        text = note.text
        content = fingerprint(text.encode())
        rows = [_Row(None, aside) for aside in note.asides]
        rows += [_Row(version) for version in versions]
        here = [
            row
            for row in rows
            if (row.aside.text == text if row.aside else row.version.content == content)
        ]
        if here:
            self._here = here[-1]
        else:
            base = tree.current if note.base is None else note.base
            self._here = _Row(None, Aside(text, base))
            if rows:
                rows.insert(0, self._here)
        self._rows = rows

        nodes = []  # text that was not written has no number, so it gets a negative one
        for place, (version, aside) in enumerate(rows):
            if aside:
                nodes.append((-1 - place, aside.base))
            else:
                nodes.append((version.number, version.parent))
        self.view.set_lanes(lay_out(nodes), self._dot_colors(tree.current))
        now = time.time()
        texts = [_describe(row, now) for row in rows]
        self._set_texts(texts or ["no versions yet, :w keeps them"])
        for line, row in enumerate(rows or [None]):
            ends = self._line_start(line), self._line_end(line)
            if row is not None and row == self._here:
                self._buffer.apply_tag(self._current_tag, *ends)
            elif row is None or not row.version or row.version.number != tree.current:
                self._buffer.apply_tag(self._closed_tag, *ends)
        if rows:
            place = rows.index(stay if stay in rows else self._here)
            self._buffer.place_cursor(self._line_start(place))
            self._scroll_to_cursor()
        self._shown = None  # its text may be another one now
        self._on_cursor()

    def _dot_colors(self, current):
        """The same as the text of each: this one, the file's, and all others."""
        names = []
        for row in self._rows:
            if row == self._here:
                names.append("current")
            elif row.version and row.version.number == current:
                names.append("text")
            else:
                names.append("closed")
        return names

    def _set_texts(self, texts):
        buffer = self._buffer
        if texts != self._texts():
            buffer.begin_irreversible_action()
            buffer.set_text("\n".join(texts))
            buffer.end_irreversible_action()
        buffer.remove_all_tags(*buffer.get_bounds())

    # --- looking at a version, and taking it

    def set_in_use(self, in_use):
        """The keyboard came here, or left."""
        if in_use != self._in_use:
            self._in_use = in_use
            self._look()

    def _on_cursor(self, *_):
        if not self._idle:
            self._idle = GLib.idle_add(self._on_idle)

    def _on_idle(self):
        self._idle = 0
        self._look()
        return GLib.SOURCE_REMOVE

    def _look(self):
        row = None
        if self._in_use and self._rows and self._note is self._window.note:
            row = self._rows[self._row()]
            if row == self._here:
                row = None
        if row is None:
            self._window.peek(None)
        elif row != self._shown:
            self._window.peek(self._text_of(row))
        self._shown = row

    def _text_of(self, row):
        """None if it can't be read, which the bottom line says."""
        if row.aside:
            return row.aside.text
        try:
            return self._versions.data(row.version).decode()
        except (OSError, UnicodeDecodeError) as error:
            why = getattr(error, "strerror", None) or "it is not text"
            self._window.say(f"can't show version {row.version.number}: {why}")
            return None

    def _enter(self):
        note = self._window.note
        row = self._rows[self._row()] if self._rows else None
        if row is None or row == self._here:
            return True
        if not note.view.get_editable():
            self._window.refuse_edit()
            return True
        text = self._text_of(row)
        if text is None:
            return True
        asides = [aside for aside in note.asides if aside != row.aside]
        unwritten = self._here.aside
        if unwritten and unwritten not in asides:
            asides.insert(0, unwritten)
        note.put(text, row.aside.base if row.aside else row.version.number, asides)
        self._load(_Row(None, row.aside) if row.aside else row)
        if row.version and note.modified:
            self._window.say(f"version {row.version.number}, :w writes it")
        return True


def _describe(row, now):
    if row.aside:
        return "not written yet"
    number = row.version.number
    text = f"{number}  {age(row.version.when, now)}"
    return text if number else f"{text}, original"


class _TreeView(ListView):
    """Draws the tree to the left of the text."""

    _lanes = ()  # for each line
    _dots = ()  # the name of its color

    def set_lanes(self, lanes, dots):
        self._lanes, self._dots = lanes, dots
        # Every line has its dot in a lane, and others may pass further to the right.
        last = max(
            (max(one.lane, *one.passing, *one.joining, 0) for one in lanes), default=-1
        )
        self.set_left_margin(MARGIN + (last + 1) * LANE_WIDTH + (4 if lanes else 0))
        self.queue_draw()

    def do_snapshot_layer(self, layer, snapshot):
        ListView.do_snapshot_layer(self, layer, snapshot)
        if layer != Gtk.TextViewLayer.BELOW_TEXT:
            return
        for start, top, height in self._visible_lines():
            row = start.get_line()
            if row < len(self._lanes):
                self._draw_lanes(snapshot, row, top, height)

    def _draw_lanes(self, snapshot, row, top, height):
        here = self._lanes[row]
        bottom = top + height
        middle = (bottom + top + self.get_pixels_above_lines()) / 2
        x = _lane_x(here.lane)
        path = Gsk.PathBuilder.new()
        for lane in here.passing:
            path.move_to(_lane_x(lane), top)
            path.line_to(_lane_x(lane), bottom)
        for lane in here.joining:
            path.move_to(_lane_x(lane), top)
            half = (top + middle) / 2
            path.cubic_to(_lane_x(lane), half, x, half, x, middle)
        if here.goes_on:
            path.move_to(x, middle)
            path.line_to(x, bottom)
        color = faded(self.colors["text"], 0.3)
        snapshot.append_stroke(path.to_path(), Gsk.Stroke.new(1), color)
        size = 7
        color = self.colors[self._dots[row]]
        # Nothing of the line may shine through.
        ground = self.colors["background"]
        fill(snapshot, ground, x - size / 2, middle, size, size / 2)
        fill(snapshot, color, x - size / 2, middle, size, size / 2)


def _lane_x(lane):
    return MARGIN + lane * LANE_WIDTH + 4.5
