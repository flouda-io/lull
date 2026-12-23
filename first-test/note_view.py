# SPDX-License-Identifier: GPL-3.0-or-later
"""The text area. Draws everything that isn't text: bullets, checkboxes, quote
bars, rules, the guides beside nested lists, and the current line."""

from gi.repository import GLib, Graphene, Gsk, Gtk, GtkSource

from colors import faded

MARGIN = 24
QUOTE_INDENT = 18
BAR_WIDTH = 3
ROW_SPACE = 14  # above a table row that has a line above it
ROW_LINE = 5  # where in that space the line goes: letters need less room above it


class NoteView(GtkSource.View):
    """preview is set once the LivePreview exists, colors comes with it."""

    preview = None
    colors = None
    _font = None  # what lists and tables were last measured with
    _measured_width = 0

    def do_snapshot_layer(self, layer, snapshot):
        # GtkSourceView's own drawing is left out on purpose. We use none of it,
        # and it is where hidden text crashed GTK (GTK issue 8346).
        if layer != Gtk.TextViewLayer.BELOW_TEXT or self.preview is None:
            return
        self._check_font()
        visible = self.get_visible_rect()
        where, _ = self.get_line_at_y(visible.y)
        while True:
            top, height = self.get_line_yrange(where)
            if top > visible.y + visible.height:
                break
            self._draw_line(snapshot, where, top, height)
            if not where.forward_line():
                break

    def _draw_line(self, snapshot, start, top, height):
        found = self.preview.decorations(start.get_offset())
        text = self.colors["text"]
        width = self.get_width() - 2 * MARGIN
        if found.current:
            # Halfway into the space above, so the text sits in the middle.
            space = ROW_LINE if found.row_line else self.get_pixels_above_lines() / 2
            line = _rect(MARGIN / 2, top + space, width + MARGIN, height)
            snapshot.append_color(faded(text, 0.05), line)
        for depth, color in enumerate(found.quotes):
            bar = _rect(MARGIN + depth * QUOTE_INDENT, top, BAR_WIDTH, height)
            snapshot.append_color(faded(self.colors[color], 0.6), bar)
        left = MARGIN + len(found.quotes) * QUOTE_INDENT
        if found.row_line:
            room = min(found.table_width, MARGIN + width - left)
            snapshot.append_color(
                faded(text, 0.12), _rect(left, top + ROW_LINE, room, 1)
            )
        for x in found.columns:
            line = _rect(round(left + x), top, 1, height)
            snapshot.append_color(faded(text, 0.2), line)
        for offset in found.guides:
            place = self._place(offset)
            guide = _rect(round(_sign_center(place)), top, 1, height)
            snapshot.append_color(faded(text, 0.2), guide)
        if found.sign:
            kind, offset = found.sign
            place = self._place(offset)
            room = MARGIN + width - place.x
            if kind == "rule" and found.table_width:
                kind, room = "header", min(found.table_width, room)
            self._draw_sign(snapshot, kind, place, room)
        if found.number:
            number, offset = found.number
            self._draw_number(snapshot, number, self._place(offset))

    def _draw_number(self, snapshot, number, place):
        layout = self.create_pango_layout(number)
        # On the same bottom edge, in case something else makes the line higher.
        y = place.y + place.height - layout.get_pixel_size()[1]
        snapshot.save()
        snapshot.translate(Graphene.Point().init(place.x, y))
        snapshot.append_layout(layout, self.colors["bullet"])
        snapshot.restore()

    def _draw_sign(self, snapshot, kind, place, width):
        middle = place.y + place.height * 0.55
        if kind in ("rule", "header"):
            line = _rect(place.x, round(middle), width, 2)
            strength = 0.4 if kind == "header" else 0.12
            snapshot.append_color(faded(self.colors["text"], strength), line)
        elif kind == "bullet":
            size = place.height * 0.24
            x = _sign_center(place) - size / 2
            _fill(snapshot, self.colors["bullet"], x, middle, size, size / 2)
        else:
            self._draw_checkbox(snapshot, kind, _sign_center(place), middle, place)

    def _draw_checkbox(self, snapshot, kind, center, middle, place):
        size = round(place.height * 0.6)
        x = center - size / 2
        inside = self.colors["background"]
        if kind == "done":
            _fill(snapshot, self.colors["accent"], x, middle, size, 3)
            points = ((0.24, 0.02), (0.43, 0.2), (0.76, -0.2))
            _stroke(snapshot, inside, x, middle, size, points)
            return
        border = faded(self.colors["text"], 0.6)
        _fill(snapshot, border, x, middle, size, 3)
        _fill(snapshot, inside, x + 1.5, middle, size - 3, 2)
        if kind == "dropped":
            _stroke(snapshot, border, x, middle, size, ((0.28, 0), (0.72, 0)))

    def _place(self, offset):
        """The rectangle of one character."""
        where = self.get_buffer().get_iter_at_offset(offset)
        # GTK forgets to leave out hidden characters here, so do it ourselves.
        where.set_line_index(where.get_visible_line_index())
        return self.get_iter_location(where)

    def _check_font(self):
        """Lists and tables are measured, so look again when that would change."""
        font = self.get_pango_context().get_font_description().to_string()
        width = self.get_width()
        if font != self._font:
            GLib.idle_add(self._run_once, self.preview.lay_out)
        if width != self._measured_width or font != self._font:
            GLib.idle_add(self._run_once, self.preview.lay_out_tables)
        self._font, self._measured_width = font, width

    def _run_once(self, action):
        action()
        return GLib.SOURCE_REMOVE


def _sign_center(place):
    """The same for every sign, so that mixed lists and their guides line up."""
    return place.x + place.height * 0.3


def _stroke(snapshot, color, x, middle, size, points):
    """A line through points given as parts of size, from the left and the middle."""
    path = Gsk.PathBuilder.new()
    for i, (right, down) in enumerate(points):
        draw = path.line_to if i else path.move_to
        draw(x + right * size, middle + down * size)
    snapshot.append_stroke(path.to_path(), Gsk.Stroke.new(2), color)


def _rect(x, y, width, height):
    return Graphene.Rect().init(x, y, width, height)


def _fill(snapshot, color, x, middle, size, radius):
    square = _rect(x, middle - size / 2, size, size)
    shape = Gsk.RoundedRect()
    shape.init_from_rect(square, radius)
    snapshot.push_rounded_clip(shape)
    snapshot.append_color(color, square)
    snapshot.pop()
