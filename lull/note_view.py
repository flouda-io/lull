# SPDX-License-Identifier: GPL-3.0-or-later
"""The text area. Draws everything that isn't text: bullets, checkboxes, quote
bars, rules, the guides beside nested lists, and the current line."""

from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk, GtkSource

from lull.colors import faded

MARGIN = 24
QUOTE_INDENT = 18
BAR_WIDTH = 3
HIGHLIGHT_REACH = 6  # how far the current line sticks out beside the text
HIGHLIGHT_RADIUS = 6
ROW_SPACE = 14  # above a table row that has a line above it
ROW_LINE = 5  # where in that space the line goes: letters need less room above it
SELECTION_STRENGTH = 0.3


class NoteView(GtkSource.View):
    """preview is set once the LivePreview exists, set_colors must come before it."""

    preview = None
    search_tags = ()  # what colors matches in the text, the later ones on top
    colors = None
    _font = None  # what lists and tables were last measured with
    _measured_size = (0, 0)
    _typing_below = False
    _caret_away = False
    _caret_was_visible = True
    _rows_past_end = 0  # how far below the last line was clicked
    _odd_frame = False

    def __init__(self, **properties):
        super().__init__(**properties)
        self.highlight_colors = {}  # by name, the later ones on top
        self._highlights = {}
        click = Gtk.GestureClick()
        # Before GTK's own handling, which moves the cursor to the last line.
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", self._on_click)
        self.add_controller(click)

    def set_colors(self, colors):
        self.colors = colors
        selected = faded(colors["selection"], SELECTION_STRENGTH)
        self.highlight_colors = {
            "selection": selected,
            "block": selected,
            "yank": faded(colors["accent"], 0.25),
        }

    def when_sized(self, action):
        """Do this now, or as soon as a new view is on screen. Scrolling in one without
        a size moves the text into its corner, over the margins."""

        def on_frame(*_):
            if not self.get_height():
                return GLib.SOURCE_CONTINUE
            action()
            return GLib.SOURCE_REMOVE

        if self.get_height():
            action()
        else:
            self.add_tick_callback(on_frame)

    def measure_again(self):
        """After the text or its tags changed. GTK would only notice new line heights
        while it draws, when it is too late for the scrollbar. It warns about that."""
        self.queue_allocate()

    # --- the caret

    def set_typing_below(self, typing):
        """Hide the caret here while something is typed in the bottom line."""
        self._typing_below = typing
        self._update_caret()

    @property
    def rows_past_end(self):
        return 0 if self.get_buffer().get_has_selection() else self._rows_past_end

    @rows_past_end.setter
    def rows_past_end(self, rows):
        self._rows_past_end = rows
        self._update_caret()
        self.queue_draw()

    def go_past_end(self, rows):
        """Put the caret this far below the last line, and scroll to it."""
        height = self._row_height()
        # No further than what still fits below a last line at the top.
        rows = self.rows_past_end = min(rows, self.get_bottom_margin() // height)
        if not rows:
            self.scroll_mark_onscreen(self.get_buffer().get_insert())
            return
        visible = self.get_visible_rect()
        bottom = self._text_bottom() + rows * height
        hidden_below = bottom - (visible.y + visible.height)
        hidden_above = visible.y - (bottom - height)
        scroll = self.get_vadjustment()
        if hidden_below > 0:
            scroll.set_value(scroll.get_value() + hidden_below)
        elif hidden_above > 0:
            scroll.set_value(scroll.get_value() - hidden_above)

    def _update_caret(self):
        # Below the last line we draw the caret ourselves. Vim hides it too at times,
        # for ":" and some selections, so put back what was there.
        away = self._typing_below or bool(self._rows_past_end)
        if away and not self._caret_away:
            self._caret_was_visible = self.get_cursor_visible()
            self.set_cursor_visible(False)
        elif self._caret_away and not away:
            self.set_cursor_visible(self._caret_was_visible)
        self._caret_away = away

    def _on_click(self, _gesture, _presses, x, y):
        if not self.get_cursor_visible() and not self._rows_past_end:
            return  # the caret is in the bottom line
        if not self.get_editable():
            return
        _, y = self.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(x), int(y))
        below = y - self._text_bottom()
        self.rows_past_end = below // self._row_height() + 1 if below >= 0 else 0

    def _text_bottom(self):
        top, height = self.get_line_yrange(self.get_buffer().get_end_iter())
        return top + height

    def _row_height(self):
        text_height = self.create_pango_layout("0").get_pixel_size()[1]
        return text_height + self.get_pixels_above_lines()

    # --- drawing

    def do_snapshot_layer(self, layer, snapshot):
        # GtkSourceView's own drawing is left out on purpose. We use none of it,
        # and it is where hidden text crashed GTK (GTK issue 8346).
        if layer != Gtk.TextViewLayer.BELOW_TEXT or self.preview is None:
            return
        self._check_font()
        self._repaint_all(snapshot)
        for where, top, height in self._visible_lines():
            self._draw_line(snapshot, where, top, height)
        if self.rows_past_end:
            self._draw_past_end(snapshot)

    def _visible_lines(self):
        """The start, top and height of each line in sight."""
        visible = self.get_visible_rect()
        where, _ = self.get_line_at_y(visible.y)
        while True:
            top, height = self.get_line_yrange(where)
            if top > visible.y + visible.height:
                break
            yield where.copy(), top, height
            if not where.forward_line():
                break

    def _repaint_all(self, snapshot):
        """GTK only repaints where something changed, and measures letters a little
        too small for that, so specks of old text would stay behind. A see-through
        layer that is different every time makes it repaint the whole note."""
        self._odd_frame = not self._odd_frame
        layer = Gdk.RGBA(red=float(self._odd_frame), alpha=0)
        visible = self.get_visible_rect()
        everything = _rect(visible.x, visible.y, self.get_width(), self.get_height())
        snapshot.append_color(layer, everything)

    def set_highlight(self, name, ranges):
        """Color pieces of text, given as pairs of offsets. name is one of the
        colors in highlight_colors. The selection takes care of itself."""
        self._highlights[name] = ranges
        self.queue_draw()

    def _draw_highlights(self, snapshot, start, top, height, space):
        """GTK draws selections from the top of the space above a line, which looks
        uneven, so it draws none and we do. Rows of text get equal room on both
        sides, and touch each other."""
        ranges = dict(self._highlights)
        bounds = self.get_buffer().get_selection_bounds()
        if bounds:
            ranges["selection"] = [tuple(where.get_offset() for where in bounds)]
        line_start = start.get_offset()
        line_end = line_start + start.get_chars_in_line()
        rows = None
        for name, color in self.highlight_colors.items():
            for first, last in ranges.get(name, ()):
                if first < line_end and last > line_start and first < last:
                    if rows is None:
                        rows = self._rows(start, top + space, height)
                    for row in rows:
                        self._draw_highlight_row(snapshot, color, row, first, last)

    def _rows(self, start, top, height):
        """The rows a line wraps into: their first and last offset, whether the line
        goes on after them, and their top and bottom."""
        starts = [start.copy()]
        while True:
            where = starts[-1].copy()
            self.forward_display_line(where)
            same_line = where.get_line() == start.get_line()
            if not same_line or where.compare(starts[-1]) <= 0 or where.is_end():
                break
            starts.append(where)
        end = start.copy()
        if not end.ends_line():
            end.forward_to_line_end()
        offsets = [where.get_offset() for where in starts] + [end.get_offset()]
        gap = self.get_pixels_inside_wrap() / 2
        tops = [self._place(offset).y - gap for offset in offsets[1:-1]]
        edges = [top, *tops, top + height]
        return [
            (offsets[i], offsets[i + 1], i < len(starts) - 1, edges[i], edges[i + 1])
            for i in range(len(starts))
        ]

    def _draw_highlight_row(self, snapshot, color, row, first, last):
        start, end, goes_on, top, bottom = row
        if last <= start or first > end or (goes_on and first == end):
            return
        # Past the end of the row, or from before it, it fills the whole side.
        to_edge = last > end or (goes_on and last == end)
        from_edge = first < start or (first == start and to_edge)
        left, right = self._highlight_sides()
        if not from_edge:
            left = self._place(max(first, start)).x
        if not to_edge:
            right = self._place(last).x
        if right > left:
            box = _rect(left, top, right - left, bottom - top)
            snapshot.append_color(color, box)

    def _highlight_sides(self):
        beside = MARGIN - HIGHLIGHT_REACH
        return beside, self.get_width() - beside

    def _draw_past_end(self, snapshot):
        """The current line and the caret, where there is no text yet."""
        height, above = self._row_height(), self.get_pixels_above_lines()
        top = self._text_bottom() + (self.rows_past_end - 1) * height
        self._draw_highlight(snapshot, top + above / 2, height)
        letter = self.create_pango_layout("0").get_pixel_size()[0]
        width = letter if self.get_overwrite() else 2  # overwrite is normal mode
        caret = _rect(MARGIN, top + above, width, height - above)
        snapshot.append_color(self.colors["accent"], caret)

    def _draw_highlight(self, snapshot, top, height):
        left, right = self._highlight_sides()
        line = _rect(left, top, right - left, height)
        _rounded(snapshot, faded(self.colors["text"], 0.05), line, HIGHLIGHT_RADIUS)

    def _draw_line(self, snapshot, start, top, height):
        found = self.preview.decorations(start.get_offset())
        text = self.colors["text"]
        width = self.get_width() - 2 * MARGIN
        left = MARGIN + len(found.quotes) * QUOTE_INDENT
        if found.code:
            # GTK can do this too, but leaves out empty lines.
            block = _rect(left, top, MARGIN + width - left, height)
            snapshot.append_color(faded(text, 0.06), block)
        for depth, color in enumerate(found.quotes):
            bar = _rect(MARGIN + depth * QUOTE_INDENT, top, BAR_WIDTH, height)
            snapshot.append_color(faded(self.colors[color], 0.6), bar)
        if found.image:
            # What follows is only about the text below it.
            self._draw_image(snapshot, found.image, left, top)
            top, height = top + found.image.room, height - found.image.room
        # Halfway into the space above, so the text sits in the middle.
        space = ROW_LINE if found.row_line else self.get_pixels_above_lines() / 2
        if found.current and self.is_focus() and not self.rows_past_end:
            self._draw_highlight(snapshot, top + space, height)
        if not found.cells:
            self._draw_highlights(snapshot, start, top, height, space)
        if found.row_line:
            room = min(found.table_width, MARGIN + width - left)
            snapshot.append_color(
                faded(text, 0.12), _rect(left, top + ROW_LINE, room, 1)
            )
        for x in found.columns:
            line = _rect(round(left + x), top, 1, height)
            snapshot.append_color(faded(text, 0.2), line)
        if found.cells:
            self._draw_cells(snapshot, found.cells, start, left, top)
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

    def _draw_image(self, snapshot, image, left, top):
        box = _rect(
            left, top + self.get_pixels_above_lines(), image.width, image.height
        )
        texture = image.picture.texture
        if texture:
            smooth = Gsk.ScalingFilter.TRILINEAR
            snapshot.append_scaled_texture(texture, smooth, box)
        else:
            snapshot.append_color(faded(self.colors["text"], 0.05), box)

    def _draw_cells(self, snapshot, cells, start, left, top):
        """A table row that is not shown as text, with its highlights."""
        line_start = start.get_offset()
        marked = [
            (color, first - line_start, last - line_start)
            for name, color in self.highlight_colors.items()
            for first, last in self._highlights.get(name, ())
        ]
        for tag in self.search_tags:
            color = tag.get_property("background-rgba")
            color = faded(color, min(color.alpha, 0.5))  # the text keeps its own
            marked += [(color, *found) for found in _tagged(start, tag)]
        for cell in cells:
            for color, first, last in marked:
                for x, y, width, height in cell.boxes(first, last):
                    box = _rect(left + x, top + y, width, height)
                    snapshot.append_color(color, box)
            snapshot.save()
            snapshot.translate(Graphene.Point().init(left + cell.x, top + cell.y))
            snapshot.append_layout(cell.layout, self.colors["text"])
            snapshot.restore()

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
            fill(snapshot, self.colors["bullet"], x, middle, size, size / 2)
        else:
            self._draw_checkbox(snapshot, kind, _sign_center(place), middle, place)

    def _draw_checkbox(self, snapshot, kind, center, middle, place):
        size = round(place.height * 0.6)
        x = center - size / 2
        inside = self.colors["background"]
        if kind == "done":
            fill(snapshot, self.colors["accent"], x, middle, size, 3)
            points = ((0.24, 0.02), (0.43, 0.2), (0.76, -0.2))
            _stroke(snapshot, inside, x, middle, size, points)
            return
        border = faded(self.colors["text"], 0.6)
        fill(snapshot, border, x, middle, size, 3)
        fill(snapshot, inside, x + 1.5, middle, size - 3, 2)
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
        size = self.get_width(), self.get_height()
        if font != self._font:
            GLib.idle_add(self._run_once, self.preview.lay_out)
        if size[0] != self._measured_size[0] or font != self._font:
            GLib.idle_add(self._run_once, self.preview.lay_out_tables)
        if size != self._measured_size:
            GLib.idle_add(self._run_once, self.preview.lay_out_images)
        if size[1] != self._measured_size[1] or font != self._font:
            GLib.idle_add(self._run_once, self._make_room_below)
        self._font, self._measured_size = font, size

    def _make_room_below(self):
        """Let the last line scroll up to the top of the window, but no further."""
        self.set_bottom_margin(max(0, self.get_height() - self._row_height()))

    def _run_once(self, action):
        action()
        self.measure_again()
        return GLib.SOURCE_REMOVE


def _sign_center(place):
    """The same for every sign, so that mixed lists and their guides line up."""
    return place.x + place.height * 0.3


def _tagged(start, tag):
    """The columns between which a line has this tag."""
    found, here = [], start.copy()
    while here.get_line() == start.get_line():
        there = here.copy()
        there.forward_to_tag_toggle(tag)
        if here.has_tag(tag):
            first = here.get_offset() - start.get_offset()
            found.append((first, there.get_offset() - start.get_offset()))
        if there.equal(here):
            break
        here = there
    return found


def _stroke(snapshot, color, x, middle, size, points):
    """A line through points given as parts of size, from the left and the middle."""
    path = Gsk.PathBuilder.new()
    for i, (right, down) in enumerate(points):
        draw = path.line_to if i else path.move_to
        draw(x + right * size, middle + down * size)
    snapshot.append_stroke(path.to_path(), Gsk.Stroke.new(2), color)


def _rect(x, y, width, height):
    return Graphene.Rect().init(x, y, width, height)


def fill(snapshot, color, x, middle, size, radius):
    _rounded(snapshot, color, _rect(x, middle - size / 2, size, size), radius)


def _rounded(snapshot, color, rect, radius):
    shape = Gsk.RoundedRect()
    shape.init_from_rect(rect, radius)
    snapshot.push_rounded_clip(shape)
    snapshot.append_color(color, rect)
    snapshot.pop()


class Caret(Gtk.Widget):
    """The caret in the bottom line. color must be set before it is shown."""

    color = None

    def __init__(self):
        super().__init__(width_request=2, visible=False)

    def do_snapshot(self, snapshot):
        whole = _rect(0, 0, self.get_width(), self.get_height())
        snapshot.append_color(self.color, whole)
