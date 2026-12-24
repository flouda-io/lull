# SPDX-License-Identifier: GPL-3.0-or-later
"""What the panel's tabs share: a list of lines that vim moves around in."""

from gi.repository import GLib, Graphene, Gtk, GtkSource, Pango

from lull.colors import faded
from lull.note_view import MARGIN, NoteView, fill
from lull.preview import Decorations
from lull.suggestions import Suggestion, best
from lull.vim import Vim

# Of the lists that are not edited.
COMMANDS = (
    Suggestion("q", "q", "close the panel"),
    Suggestion("wa", "wa", "save all notes"),
    Suggestion("new", "new", "start an empty note"),
    Suggestion("noh", "noh", "clear the search highlights"),
    Suggestion("qa", "qa", "close Lull"),
    Suggestion("wqa", "wqa", "save all notes and close Lull"),
    Suggestion("qa!", "qa!", "close Lull and drop all changes"),
)


class ListTab:
    """window has say and show_status. The tab itself has to set _vim, and has show()
    and refresh(), see Panel."""

    _vim = None

    def __init__(self, window, looks):
        self._window = window
        self._prompt = ""  # a question in the bottom line
        self._answers = {}  # the keys that answer it, and what they do

        self._buffer = buffer = GtkSource.Buffer()
        buffer.set_highlight_syntax(False)
        buffer.set_highlight_matching_brackets(False)
        buffer.set_style_scheme(looks.scheme)
        colors = looks.colors
        self._folder_tag = buffer.create_tag(None, foreground_rgba=colors["folder"])
        self._current_tag = buffer.create_tag(None, foreground_rgba=colors["current"])
        self._closed_tag = buffer.create_tag(None, foreground_rgba=colors["closed"])

        self.view = view = self._new_view(buffer)
        view.set_wrap_mode(Gtk.WrapMode.NONE)
        view.set_pixels_above_lines(6)
        view.set_left_margin(MARGIN)
        view.set_right_margin(MARGIN)
        view.set_bottom_margin(MARGIN)
        view.set_colors(colors)
        view.preview = _CurrentLine(buffer)

        scroller = Gtk.ScrolledWindow(child=view)
        scroller.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.AUTOMATIC)
        scroller.add_css_class("view")
        self._question = Gtk.Label(
            xalign=0,
            valign=Gtk.Align.END,
            margin_start=8,
            margin_end=8,
            margin_bottom=8,
            wrap=True,
            wrap_mode=Pango.WrapMode.WORD_CHAR,
            visible=False,
        )
        self._question.add_css_class("suggestions")
        self.widget = Gtk.Overlay(child=scroller)
        self.widget.add_overlay(self._question)

    def _new_view(self, buffer):
        return ListView(buffer=buffer)

    def _read_only_vim(
        self, looks, suggestion_list, follow, refusal, commands=(), suggested=()
    ):
        """For a list that is not edited. commands and suggested are for more than what
        all of them have. window has start_note, save_all, close_panel,
        show_files, quit and quit_anyway for this."""
        window = self._window
        return Vim(
            self.view,
            {
                "q": lambda _: window.close_panel(),
                "q!": lambda _: window.close_panel(),
                "new": window.start_note,
                "wa": lambda _: window.save_all(),
                "wqa": lambda _: window.save_all() and window.quit(),
                "xa": lambda _: window.save_all() and window.quit(),
                "qa": lambda _: window.quit(),
                "qa!": lambda _: window.quit_anyway(),
                **dict(commands),
            },
            window.show_status,
            set_raw_anchor=lambda _mark: None,
            colors=looks.matches,
            follow=follow,
            back=lambda: False,
            reveal=lambda _everything: None,
            refuse=lambda: window.say(refusal),
            forward=lambda: False,
            suggestion_list=suggestion_list,
            complete=lambda typed: best((*suggested, *COMMANDS), typed, anywhere=False),
            mappings={"\\": window.close_panel, "-": window.show_files},
        )

    @property
    def ready(self):
        """Can the keyboard leave now, or is something being typed or asked?"""
        return not self._answers and self._vim.ready

    @property
    def status(self):
        if self._answers:
            return self._prompt, ""
        return self._vim.status

    @property
    def typing(self):
        return not self._answers and self._vim.typing

    @property
    def after_caret(self):
        return 0 if self._answers else self._vim.after_caret

    # --- questions

    def _ask(self, prompt, answers):
        self._prompt, self._answers = prompt, answers
        self._window.show_status()

    def _stop_asking(self):
        self._answers = {}
        self._question.set_visible(False)
        self._window.show_status()

    def _take_answer(self, char, ctrl):
        """Returns False if nothing was asked. Any other key keeps the question."""
        if not self._answers:
            return False
        answer = None if ctrl else self._answers.get(char)
        if answer or char in tuple("nq\x1b"):
            self._stop_asking()
        if answer:
            answer()
        return True

    def _folder_of(self, path):
        """The folder a note is in, unless it is the vault itself."""
        root = self._window.folder
        if not path or path.parent == root:
            return ""
        folder = path.parent
        return str(folder.relative_to(root) if root in folder.parents else folder)

    # --- lines of the text

    def _texts(self):
        return self._buffer.get_text(*self._buffer.get_bounds(), True).split("\n")

    def _row(self):
        return self._buffer.get_iter_at_mark(self._buffer.get_insert()).get_line()

    def _cursor_column(self):
        cursor = self._buffer.get_insert()
        return self._buffer.get_iter_at_mark(cursor).get_line_offset()

    def _line_start(self, row):
        where = self._buffer.get_start_iter()
        where.set_line(row)
        return where

    def _line_end(self, row):
        return _line_end(self._line_start(row))

    def _scroll_to_cursor(self):
        cursor = self._buffer.get_insert()
        self.view.when_sized(lambda: self.view.scroll_to_mark(cursor, 0.1, False, 0, 0))


class ListView(NoteView):
    """Without the empty space below that a note has to write in. Lines that are too
    long end in "…". The cursor's line scrolls sideways when the cursor gets there.
    unsaved_rows() returns the lines that get a dot."""

    unsaved_rows = None

    def __init__(self, **properties):
        super().__init__(**properties)
        self._idle = 0
        self._scrolled = 0  # how far, for the line that is being drawn
        self.get_buffer().connect("notify::cursor-position", self._on_cursor)
        self.connect("notify::hadjustment", self._on_adjustment)

    def _on_adjustment(self, *_):
        # This one says when the panel or the longest line gets another width.
        self.get_hadjustment().connect("changed", self._on_cursor)

    def _on_cursor(self, *_):
        if not self._idle:
            # After vim has scrolled, and before anything is drawn.
            high = GLib.PRIORITY_HIGH
            self._idle = GLib.idle_add(self._scroll_line, priority=high)

    def _scroll_line(self):
        """Keep the cursor between the start of the name and the right margin, and show
        the start of the line again as soon as that is possible."""
        self._idle = 0
        buffer = self.get_buffer()
        cursor = buffer.get_iter_at_mark(buffer.get_insert())
        place = self.get_iter_location(cursor)
        scroll = self.get_hadjustment()
        least = place.x + place.width - (self.get_width() - MARGIN)
        if least <= 0:
            scroll.set_value(0)
        else:
            most = place.x - self._name_x(cursor)
            scroll.set_value(max(least, min(scroll.get_value(), most)))
        return GLib.SOURCE_REMOVE

    def _name_x(self, where):
        """Where the name on this line starts, after the spaces before it."""
        start = where.copy()
        start.set_line_offset(0)
        while not start.ends_line() and start.get_char().isspace():
            start.forward_char()
        return self.get_iter_location(start).x

    def _cursor_x(self):
        buffer = self.get_buffer()
        return self.get_iter_location(buffer.get_iter_at_mark(buffer.get_insert())).x

    def do_snapshot_layer(self, layer, snapshot):
        if layer != Gtk.TextViewLayer.ABOVE_TEXT:
            self._scrolled = self.get_visible_rect().x
            NoteView.do_snapshot_layer(self, layer, snapshot)
            return
        dots = self.create_pango_layout("…")
        buffer = self.get_buffer()
        cursor_line = buffer.get_iter_at_mark(buffer.get_insert()).get_line()
        unsaved = self.unsaved_rows()
        scrolled = self._scrolled
        for start, top, height in self._visible_lines():
            row = start.get_line()
            stays = scrolled and row != cursor_line
            if stays:
                # GTK can only scroll all lines, so draw this one again in its place.
                self._scrolled = 0
                snapshot.save()
                snapshot.translate(Graphene.Point().init(scrolled, 0))
                self._cover(snapshot, start, top, height, 0, self.get_width())
                self._draw_text(snapshot, start, top, height)
            elif scrolled:
                # The name must not run into the space before it.
                left = scrolled + self._name_x(start)
                self._cover(snapshot, start, top, height, scrolled, left)
            end = self._shorten(snapshot, dots, start, top, height, cursor_line)
            if row in unsaved and end is not None:
                self._draw_unsaved(snapshot, dots, end, top + height)
            if stays:
                snapshot.restore()
                self._scrolled = scrolled

    def _highlight_sides(self):
        left, right = super()._highlight_sides()
        return self._scrolled + left, self._scrolled + right

    def _draw_unsaved(self, snapshot, dots, end, bottom):
        text_height = dots.get_pixel_size()[1]
        size = text_height * 0.28
        middle = bottom - text_height / 2
        fill(snapshot, self.colors["text"], end + size, middle, size, size / 2)

    def _draw_text(self, snapshot, start, top, height):
        """The text of a line as GTK draws it, with the colors of its tags."""
        end = _line_end(start)
        markup, where = "", start.copy()
        while where.compare(end) < 0:
            until = where.copy()
            until.forward_to_tag_toggle(None)
            if until.compare(end) > 0:
                until = end
            looks = {}
            for tag in where.get_tags():  # the later ones win
                for name in ("foreground", "background"):
                    if tag.get_property(f"{name}-set"):
                        looks[name] = _hex(tag.get_property(f"{name}-rgba"))
            looks = "".join(f" {name}='{color}'" for name, color in looks.items())
            text = GLib.markup_escape_text(where.get_text(until))
            markup += f"<span{looks}>{text}</span>"
            where = until
        layout = self.create_pango_layout("")
        layout.set_markup(markup)
        x = self.get_iter_location(start).x
        y = top + height - layout.get_pixel_size()[1]
        snapshot.save()
        snapshot.translate(Graphene.Point().init(x, y))
        snapshot.append_layout(layout, self.colors["text"])
        snapshot.restore()

    def _cover(self, snapshot, start, top, height, left, right):
        """Hide a part of a line, and draw what is behind the text once more. This
        is as high as the highlight of a line, or it would cut into the one above."""
        space = self.get_pixels_above_lines() / 2
        rest = Graphene.Rect().init(left, top + space, right - left, height)
        snapshot.push_clip(rest)
        snapshot.append_color(self.colors["background"], rest)
        self._draw_line(snapshot, start, top, height)
        snapshot.pop()

    def _shorten(self, snapshot, dots, start, top, height, cursor_line):
        """Returns where the visible text ends, or None if it runs out of the panel."""
        side = self._scrolled + self.get_width()
        end_x = self.get_iter_location(_line_end(start)).x
        if end_x <= side - MARGIN:
            return end_x
        # Cut before the first letter that would touch the dots.
        dots_width, dots_height = dots.get_pixel_size()
        limit = side - MARGIN - dots_width
        _, letter = self.get_iter_at_location(limit, top + height // 2)
        cut = self.get_iter_location(letter).x
        if start.get_line() == cursor_line and self._cursor_x() >= cut:
            # The cursor is in there. Leave room for the caret after the last letter.
            self._cover(snapshot, start, top, height, side - MARGIN + 2, side)
            return None

        self._cover(snapshot, start, top, height, cut, side)
        snapshot.save()
        place = Graphene.Point().init(cut, top + height - dots_height)
        snapshot.translate(place)
        snapshot.append_layout(dots, faded(self.colors["text"], 0.6))
        snapshot.restore()
        return cut + dots_width

    def _on_click(self, _gesture, _presses, x, y):
        """GTK takes a click for one on the scrolled line, so scroll back before it."""
        _, y = self.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(x), int(y))
        clicked, _ = self.get_line_at_y(y)
        buffer = self.get_buffer()
        cursor = buffer.get_iter_at_mark(buffer.get_insert())
        if clicked.get_line() != cursor.get_line():
            self.get_hadjustment().set_value(0)

    def go_past_end(self, _rows):
        self.scroll_mark_onscreen(self.get_buffer().get_insert())

    def _make_room_below(self):
        pass


class _CurrentLine:
    """What NoteView asks a LivePreview for. Here it is only the current line."""

    def __init__(self, buffer):
        self._buffer = buffer

    def decorations(self, offset):
        cursor = self._buffer.get_iter_at_mark(self._buffer.get_insert())
        cursor.set_line_offset(0)
        current = cursor.get_offset() == offset
        return Decorations(current=current and not self._buffer.get_has_selection())

    def lay_out(self):
        pass

    def lay_out_tables(self):
        pass

    def lay_out_images(self):
        pass


def _line_end(start):
    end = start.copy()
    if not end.ends_line():
        end.forward_to_line_end()
    return end


def _hex(color):
    parts = (color.red, color.green, color.blue, color.alpha)
    return "#" + "".join(f"{round(part * 255):02x}" for part in parts)
