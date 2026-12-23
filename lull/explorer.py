# SPDX-License-Identifier: GPL-3.0-or-later
"""The panel's list of files. It is text that vim edits, and :w makes the folder look
like it."""

import os
from pathlib import Path

from gi.repository import Gdk, Gio, GLib, Graphene, Gtk, GtkSource, Pango

from lull.colors import faded
from lull.file_changes import INDENT, Problem, apply, find_changes
from lull.line_origins import UNCLEAR, LineOrigins
from lull.note_view import MARGIN, NoteView, fill
from lull.preview import Decorations
from lull.suggestions import Suggestion, best
from lull.vim import Vim
from lull.zoom import Zoom

MOST_CHANGES = 12  # to list before applying them
MOST_SEARCHED = 20000  # files, to stay quick when the folder is huge
COMMANDS = (
    Suggestion("w", "w", "apply the changes"),
    Suggestion("wq", "wq", "apply them and close"),
    Suggestion("q", "q", "close the explorer"),
    Suggestion("q!", "q!", "close and drop changes"),
    Suggestion("e", "e", "read again from disk"),
    Suggestion("e!", "e!", "read again and drop changes"),
    Suggestion("noh", "noh", "clear the search highlights"),
    Suggestion("qa", "qa", "close Lull"),
)


class Explorer:
    """A tab of the panel. window has what the explorer needs from it: say, show_status,
    open_note, save_note, note_path, note_changed, files_moved, close_panel and quit."""

    def __init__(self, window, root, colors, scheme, match_colors, suggestion_list):
        self._window = window
        self.root = root
        self._loaded = False
        self._scroll_later = 0  # waiting for the panel to get its size
        self._shown = {}  # every path in the list as read from disk: is it a folder?
        self._open = set()  # folders whose contents are in the list
        self._prompt = ""  # a question in the bottom line
        self._answers = {}  # the keys that answer it, and what they do
        self._last = ""  # the key before this one
        self._yanked = False  # was the last thing to paste yanked, or cut?
        self._pasting = ""

        self._buffer = buffer = GtkSource.Buffer()
        buffer.set_highlight_syntax(False)
        buffer.set_highlight_matching_brackets(False)
        buffer.set_style_scheme(scheme)
        self._folder_tag = buffer.create_tag(None, foreground_rgba=colors["folder"])
        self._current_tag = buffer.create_tag(None, foreground_rgba=colors["current"])
        self._closed_tag = buffer.create_tag(None, foreground_rgba=colors["closed"])
        self._origins = LineOrigins(buffer)

        self.view = view = _ListView(buffer=buffer)
        self.zoom = Zoom(view, "explorer", 1)
        view.set_wrap_mode(Gtk.WrapMode.NONE)
        view.set_pixels_above_lines(6)
        view.set_left_margin(MARGIN)
        view.set_right_margin(MARGIN)
        view.set_bottom_margin(MARGIN)
        view.set_tab_width(INDENT)
        view.set_indent_width(INDENT)
        view.set_insert_spaces_instead_of_tabs(True)
        view.set_auto_indent(True)  # so that o stays in the same folder
        view.set_colors(colors)
        view.preview = _Looks(buffer)
        view.unsaved_rows = self._unsaved_rows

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

        self._vim = Vim(
            view,
            {
                "w": lambda _: self._save(),
                "w!": lambda _: self._save(),
                "wq": lambda _: self._save(close_after=True),
                "x": lambda _: self._save(close_after=True),
                "e": lambda _: self._read_again(),
                "e!": lambda _: self._load(self._cursor_path()),
                "q": lambda _: self._window.close_panel(),
                "q!": lambda _: self._drop_and_close(),
                "qa": lambda _: self._window.quit(),
                "qa!": lambda _: self._window.quit(force=True),
            },
            window.show_status,
            set_raw_anchor=lambda _mark: None,
            colors=match_colors,
            follow=self._enter,
            back=lambda: False,
            reveal=lambda _everything: None,
            refuse=lambda: None,
            forward=lambda: False,
            suggestion_list=suggestion_list,
            complete=lambda typed: best(COMMANDS, typed, anywhere=False),
            mappings={"\\": window.close_panel},
            before_search=_SearchInFolders(self),
        )
        buffer.connect("changed", self._on_changed)
        buffer.connect("end-user-action", self._on_edited)

    # --- what the panel and the window ask for

    @property
    def ready(self):
        """Can Ctrl+H leave now, or is something being typed or asked?"""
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
    def has_changes(self):
        if not self._loaded:
            return False
        try:
            return self._find_changes().size > 0
        except Problem:
            return True

    def show(self):
        """Open where it was left, or at the open note the first time."""
        if not self._loaded:
            note = self._window.note_path
            if note and self.root in note.parents:
                self._open |= {path for path in note.parents if path != self.root}
            self._load(note)
        else:
            self.refresh()

    def refresh(self):
        """Keep up with the disk and with which note is open."""
        if not self.has_changes:
            before = self._texts(), self._origins.of
            self._shown = {}
            rows = self._list(self.root, 0)
            now = [text for text, _ in rows], [origin for _, origin in rows]
            if now != before:
                self._load(self._cursor_path())
                return
        self._color()

    def handle_key(self, keyval, state):
        """Must see every key first, like Vim's."""
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        code = Gdk.keyval_to_unicode(keyval)
        char = chr(code) if code else ""
        if self._answers:
            answer = None if ctrl else self._answers.get(char)
            if answer or char in tuple("nq\x1b"):
                self._stop_asking()
            if answer:
                answer()
            return True

        commanding = not (self._vim.typing or self._vim.inserting or ctrl)
        if char:
            twice = commanding and char == self._last and char in "dy"
            self._last = char if commanding and not twice else ""
            self._pasting = char if commanding and char in "pP" else ""
            self._origins.inserted = None
            self._origins.copying = bool(self._pasting) and self._yanked
            if twice and self._is_open(self._row()) and not self._close(self._row()):
                self._vim.cancel()
                return True
            if commanding and char in "yY":
                self._yanked = True
            elif commanding and char in "dDcCxXsS":
                self._yanked = False
            elif commanding and char == "o":
                # Before the next key, but after vim has made the new line.
                GLib.idle_add(self._indent_new_line, priority=GLib.PRIORITY_HIGH)
        return self._vim.handle_key(keyval, state)

    @property
    def open_folders(self):
        return self._open

    # --- the list

    def _load(self, place=None):
        """Read the folder again, and put the cursor on the line of a path."""
        self._loaded = True
        self._shown = {}
        rows = self._list(self.root, 0)
        buffer, origins = self._buffer, self._origins
        origins.paused = True
        # Undo must not go back to before this. It would be a list of old files.
        buffer.begin_irreversible_action()
        buffer.set_text("\n".join(text for text, _ in rows))
        buffer.end_irreversible_action()
        origins.reset([origin for _, origin in rows])
        origins.paused = False
        self._color()
        self._go_to(origins.of.index(place) if place in self._shown else 0)

    def _list(self, folder, depth):
        """The lines for what is in a folder: their text and origin."""
        try:
            with os.scandir(folder) as found:
                entries = [(entry.name, entry.is_dir()) for entry in found]
        except OSError as error:
            self._window.say(f"can't read {folder.name}: {error.strerror}")
            return []
        rows = []
        entries.sort(key=lambda entry: (not entry[1], entry[0].lower()))
        for name, is_folder in entries:
            if not _listable(name):
                continue
            path = folder / name
            self._shown[path] = is_folder
            text = _line_for(name, is_folder, depth)
            rows.append((text, path))
            if is_folder and path in self._open:
                rows += self._list(path, depth + 1)
        return rows

    def _enter(self):
        """Open the note or folder on this line."""
        row = self._row()
        if not self._texts()[row].strip():
            return True
        origin = self._origins.of[row]
        if origin is None or origin is UNCLEAR:
            self._window.say("not there yet: :w first")
        elif not self._shown.get(origin, False):
            self._open_note(origin)
        elif self._is_open(row):
            self._close(row)
        else:
            self._open_folder(row)
        return True

    def _open_note(self, path):
        """The cursor stays here. Ctrl+H goes to the note."""
        window = self._window
        if not window.note_changed or path == window.note_path:
            window.open_note(path)
            return
        answers = {"d": lambda: window.open_note(path, force=True)}
        name, save = "the new note", ""
        if window.note_path:  # or else it has no name to save it under
            answers["w"] = lambda: window.save_note() and window.open_note(path)
            name, save = window.note_path.name, "w save, "
        self._ask(f"{name} has unsaved changes: {save}d drop, Esc stay", answers)

    def _is_open(self, row):
        return self._origins.of[row] in self._open

    def _open_folder(self, row):
        if self._origins.of.count(self._origins.of[row]) > 1:
            self._window.say("this is a copy: :w first")
            return
        self._unfold(row)
        self._color()
        self._go_to(row)

    def _close(self, row):
        """Returns False if there are changes in the folder, which would be lost."""
        if not self._fold(row):
            self._window.say("there are changes in this folder: :w first")
            return False
        self._color()
        self._go_to(row)
        return True

    def _unfold(self, row):
        folder = self._origins.of[row]
        self._open.add(folder)
        rows = self._list(folder, _depth(self._line(row)) + 1)
        if rows:
            text = "".join(f"\n{text}" for text, _ in rows)
            self._change_quietly(lambda: self._buffer.insert(self._line_end(row), text))
            self._origins.show(row + 1, [origin for _, origin in rows])

    def _fold(self, row, remember=True):
        """Returns False if there are changes in the folder. remember its lines if they
        may have been copied."""
        folder, texts = self._origins.of[row], self._texts()
        depth = _depth(texts[row])
        last = row
        while last + 1 < len(texts) and _depth(texts[last + 1]) > depth:
            last += 1
        inside = range(row + 1, last + 1)
        origins = [self._origins.of[line] for line in inside]
        expected = [path for path in self._shown if folder in path.parents]
        same = sorted(filter(None, origins), key=str) == sorted(expected, key=str)
        if not same or not all(
            texts[line].strip().rstrip("/") == origin.name
            and _depth(texts[line]) - depth == len(origin.relative_to(folder).parts)
            for line, origin in zip(inside, origins, strict=True)
        ):
            return False
        self._open.discard(folder)
        for path in expected:
            self._open.discard(path)
            del self._shown[path]
        if inside:
            self._origins.hide(row + 1, last, remember)
            ends = self._line_end(row), self._line_end(last)
            self._change_quietly(lambda: self._buffer.delete(*ends))
        return True

    def _change_quietly(self, change):
        """Opening and closing folders is no edit. Undoing it would look like one."""
        self._origins.paused = True
        self._buffer.begin_irreversible_action()
        change()
        self._buffer.end_irreversible_action()
        self._origins.paused = False

    def fold_for_search(self, fold, unfold):
        """Close and open folders without moving the cursor. Those that were cut or
        copied stay as they are."""
        for folders, change in (
            (sorted(fold, reverse=True), lambda row: self._fold(row, remember=False)),
            (sorted(unfold), self._unfold),
        ):
            for folder in folders:
                if self._origins.of.count(folder) == 1:
                    change(self._origins.of.index(folder))
        if fold or unfold:
            self._color()

    def _on_changed(self, _buffer):
        if not self._origins.paused:
            self._color()

    # --- editing help

    def _on_edited(self, _buffer):
        """Give pasted lines the indentation of the place where they are now. This
        still belongs to the paste, so one undo takes back both."""
        pasting, self._pasting = self._pasting, ""
        if not pasting or not self._origins.inserted:
            return
        first, last = self._origins.inserted
        texts = self._texts()
        while not texts[first].strip():
            if first == last:
                return
            first += 1
        beside = first - 1 if pasting == "p" else last + 1
        depth = 0
        if 0 <= beside < len(texts) and texts[beside].strip():
            depth = _depth(texts[beside])
            if pasting == "p" and self._is_open(beside):
                depth += 1
        shift = (depth - _depth(texts[first])) * INDENT
        for row in range(first, last + 1):
            start = self._line_start(row)
            if shift > 0 and texts[row].strip():
                self._buffer.insert(start, " " * shift)
            elif shift < 0:
                end = start.copy()
                spaces = len(texts[row]) - len(texts[row].lstrip(" "))
                end.forward_chars(min(-shift, spaces))
                self._buffer.delete(start, end)

    def _indent_new_line(self):
        """After o on an open folder, the new line belongs in it."""
        row = self._row()
        blank = not self._texts()[row].strip()
        if self._vim.inserting and row and blank and self._is_open(row - 1):
            self._buffer.insert_at_cursor(" " * INDENT)
        return GLib.SOURCE_REMOVE

    # --- applying the changes

    def _find_changes(self):
        texts, origins = self._texts(), self._origins.of
        if len(texts) != len(origins):
            raise Problem("lost track of the lines: :e! reads them again")
        for text, origin in zip(texts, origins, strict=True):
            if origin is UNCLEAR and text.strip():
                name = text.strip()
                raise Problem(
                    f"there are several {name}, so I can't tell which this is"
                )
        return find_changes(self.root, texts, origins, self._shown)

    def _save(self, close_after=False):
        try:
            changes = self._find_changes()
        except Problem as problem:
            self._window.say(str(problem))
            return
        if not changes.size:
            self._window.say("no changes")
            if close_after:
                self._window.close_panel()
            return
        if changes.size == len(changes.new):
            self._apply(changes, close_after)  # nothing that is there already changes
            return
        lines = changes.describe(self.root)
        if len(lines) > MOST_CHANGES:
            more = len(lines) - MOST_CHANGES
            lines = [*lines[:MOST_CHANGES], f"and {more} more"]
        self._question.set_label("\n".join(lines))
        self._question.set_visible(True)
        apply_them = {"y": lambda: self._apply(changes, close_after)}
        self._ask("apply these changes? y / n", apply_them)

    def _ask(self, prompt, answers):
        self._prompt, self._answers = prompt, answers
        self._window.show_status()

    def _stop_asking(self):
        self._answers = {}
        self._question.set_visible(False)
        self._window.show_status()

    def _apply(self, changes, close_after):
        try:
            apply(self.root, changes, _trash)
        except OSError as error:
            self._window.say(f"stopped: {error.strerror or error}")
            return
        self._open = {changes.relocate(path) for path in self._open}
        self._window.files_moved(changes.relocate)
        self._load(changes.targets.get(self._row()))
        self._window.say("done")
        if close_after:
            self._window.close_panel()

    def _read_again(self):
        if self.has_changes:
            self._window.say("unsaved changes: :w first, or :e! to drop them")
        else:
            self._load(self._cursor_path())

    def drop_changes(self):
        if self._loaded:
            self._load(self._cursor_path())

    def _drop_and_close(self):
        self.drop_changes()
        self._window.close_panel()

    # --- lines of the text

    def _color(self):
        """Folders, the current note and closed ones differ. New lines are normal text."""
        note = self._window.note_path
        self._buffer.remove_all_tags(*self._buffer.get_bounds())
        for row, text in enumerate(self._texts()):
            ends = self._line_start(row), self._line_end(row)
            if text.rstrip().endswith("/"):
                self._buffer.apply_tag(self._folder_tag, *ends)
                continue
            origin = self._origins.of[row] if row < len(self._origins.of) else None
            if origin is not None and origin is not UNCLEAR:
                tag = self._current_tag if origin == note else self._closed_tag
                self._buffer.apply_tag(tag, *ends)

    def _unsaved_rows(self):
        """The lines of notes with unsaved changes, for a dot beside them."""
        note = self._window.note_path
        if not note or not self._window.note_changed:
            return set()
        return {row for row, origin in enumerate(self._origins.of) if origin == note}

    def _line(self, row):
        ends = self._line_start(row), self._line_end(row)
        return self._buffer.get_text(*ends, True)

    def _texts(self):
        return self._buffer.get_text(*self._buffer.get_bounds(), True).split("\n")

    def _row(self):
        return self._buffer.get_iter_at_mark(self._buffer.get_insert()).get_line()

    def _cursor_path(self):
        origin = self._origins.of[self._row()]
        return None if origin is UNCLEAR else origin

    def _line_start(self, row):
        where = self._buffer.get_start_iter()
        where.set_line(row)
        return where

    def _line_end(self, row):
        where = self._line_start(row)
        if not where.ends_line():
            where.forward_to_line_end()
        return where

    def _go_to(self, row):
        """Put the cursor on the name, after the indentation."""
        where = self._line_start(row)
        text = self._texts()[row]
        where.forward_chars(len(text) - len(text.lstrip(" ")))
        self._buffer.place_cursor(where)
        if self.view.get_height():
            self._scroll_to_cursor()
        elif not self._scroll_later:
            # Just opened. Scrolling in a panel without a size moves the text into its
            # corner, over the margins.
            self._scroll_later = self.view.add_tick_callback(self._on_frame)

    def _on_frame(self, view, _clock):
        if not view.get_height():
            return GLib.SOURCE_CONTINUE
        self._scroll_later = 0
        self._scroll_to_cursor()
        return GLib.SOURCE_REMOVE

    def _scroll_to_cursor(self):
        self.view.scroll_to_mark(self._buffer.get_insert(), 0.1, False, 0, 0)


class _SearchInFolders:
    """Opens closed folders with a match in them. Those that no longer match while
    typing goes on are closed again."""

    def __init__(self, explorer):
        self._explorer = explorer
        self._found = []  # everything in the folder: the line it would get, and its path
        self._opened = set()  # by the search that is being typed

    def begin(self):
        self._found = _find_everything(self._explorer.root)
        self._opened = set()

    def type(self, pattern):
        wanted = self._closed_with_match(pattern, self._opened)
        self._explorer.fold_for_search(self._opened - wanted, wanted - self._opened)
        self._opened = wanted

    def cancel(self):
        self.type(None)

    def repeat(self, pattern):
        """After Enter, or for n. What is open now stays open."""
        self._opened = set()
        self._found = _find_everything(self._explorer.root)
        self._explorer.fold_for_search((), self._closed_with_match(pattern, ()))

    def _closed_with_match(self, pattern, opened):
        """The folders to open, without those that were open before the search."""
        if pattern is None:
            return set()
        root = self._explorer.root
        folders = set()
        for line, path in self._found:
            if path.parent not in folders and pattern.search(line):
                folders.update(one for one in path.parents if root in one.parents)
        return folders - (self._explorer.open_folders - set(opened))


class _ListView(NoteView):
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


class _Looks:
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


def _line_end(start):
    end = start.copy()
    if not end.ends_line():
        end.forward_to_line_end()
    return end


def _hex(color):
    parts = (color.red, color.green, color.blue, color.alpha)
    return "#" + "".join(f"{round(part * 255):02x}" for part in parts)


def _line_for(name, is_folder, depth):
    return " " * INDENT * depth + name + ("/" if is_folder else "")


def _find_everything(root):
    """What the list would show with every folder open: lines and their paths."""
    found = []
    for place, folders, files in os.walk(root):
        folders[:] = filter(_listable, folders)  # it goes on into these
        folder = Path(place)
        depth = len(folder.relative_to(root).parts)
        for names, are_folders in ((folders, True), (files, False)):
            for name in filter(_listable, names):
                found.append((_line_for(name, are_folders, depth), folder / name))
        if len(found) > MOST_SEARCHED:
            break
    return found


def _depth(text):
    text = text.expandtabs(INDENT)
    return (len(text) - len(text.lstrip())) // INDENT


def _listable(name):
    """Hidden files stay out, and so do the rare names that a line of text can't show
    exactly."""
    if name.startswith(".") or name != name.strip() or len(name.splitlines()) != 1:
        return False
    return "\t" not in name and name.isprintable()


def _trash(path):
    try:
        Gio.File.new_for_path(str(path)).trash(None)
    except GLib.Error as error:
        raise OSError(error.message) from error
