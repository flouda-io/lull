# SPDX-License-Identifier: GPL-3.0-or-later
"""The window, and everything about files. bin/lull starts it."""

import argparse
import re
from pathlib import Path
from urllib.parse import unquote

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, GtkSource, Pango

from lull.colors import (
    CodeHighlighter,
    faded,
    source_scheme,
    theme_colors,
)
from lull.completions import complete
from lull.explorer import Explorer
from lull.files import note_path, read, write
from lull.note_view import MARGIN, Caret, NoteView
from lull.panel import Panel
from lull.preview import LivePreview
from lull.suggestions import Source, Suggestion, SuggestionList, Suggestions
from lull.vim import Vim
from lull.zoom import KEYS as ZOOM_KEYS
from lull.zoom import Zoom

APP_ID = "net.flouda.Lull"

# Sizes and spacing only. Every color comes from the user's theme.
CSS = """
.status { margin: 6px 12px; }
.side { border-left: 1px solid alpha(currentColor, 0.1); }
/* note_view.py draws it instead. */
.note text selection, .explorer text selection { background: transparent; color: transparent; }
.suggestions {
  padding: 4px;
  border: 1px solid alpha(currentColor, 0.1);
  border-radius: 10px;
  background: @popover_bg_color;
  color: @popover_fg_color;
  box-shadow: 0 2px 8px @popover_shade_color;
}
label.suggestions { padding: 8px 12px; }
.suggestions > box { padding: 3px 10px; border-radius: 6px; }
.suggestions .chosen { background: alpha(currentColor, 0.12); }
"""
TEXT_SIZE = 1.15  # compared to the desktop's normal text
LINE_LENGTH = 120  # in characters, roughly, since letters differ in width
LETTER_WIDTH = 7.9  # the average in pixels, at the normal text size
TAB_WIDTH = 4  # in spaces, which is also what the Tab key types
VIEWING_MODES = ("live", "read-only", "source")

# A link to a heading that is being typed: [text](#head
HEADING_LINK = re.compile(r"\]\(#(?P<typed>[^()]+)$")
REST_OF_LINK = re.compile(r"[^()\s]*\)")


class Window(Adw.ApplicationWindow):
    def __init__(self, app, folder, path=None):
        """path can be a note that does not exist yet, or None for a nameless one."""
        super().__init__(application=app)
        self.set_default_size(900, 900)
        self._folder = folder  # where names typed after :e and :w start
        self._path = None
        self._on_disk = None  # the file as we last read or wrote it
        self._message = ""
        self._panel = Panel()
        # Where followed links came from, and where Ctrl+O came from: (path, offset).
        self._history = []
        self._undone = []

        self._buffer = GtkSource.Buffer()
        self._buffer.set_highlight_syntax(False)
        self._buffer.set_highlight_matching_brackets(False)
        self._view = view = NoteView(buffer=self._buffer)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        # All the spacing goes above lines. Any gap below a line with hidden text can
        # crash GTK when drawing or clicking there (GTK issue 8346, still in 4.24.2).
        view.set_pixels_above_lines(6)
        view.set_pixels_below_lines(0)
        view.set_pixels_inside_wrap(4)
        view.set_left_margin(MARGIN)
        view.set_right_margin(MARGIN)
        view.set_tab_width(TAB_WIDTH)
        view.set_indent_width(TAB_WIDTH)
        view.set_insert_spaces_instead_of_tabs(True)

        self._column = Adw.ClampScrollable(child=view)
        self._zoom = Zoom(view, "note", TEXT_SIZE)
        self._line_length = LINE_LENGTH
        self._set_column_width()

        scroller = Gtk.ScrolledWindow(child=self._column)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.add_css_class("view")

        self._status = Gtk.Label(ellipsize=Pango.EllipsizeMode.START)
        self._caret = Caret()
        self._remark = Gtk.Label(margin_start=18)
        self._typing_line = Gtk.Box()
        for part in (self._status, self._caret, self._remark):
            self._typing_line.append(part)
        # A long path loses its start, not the name of the note.
        self._path_label = Gtk.Label(ellipsize=Pango.EllipsizeMode.START)
        self._dot = Gtk.Label(label="•", margin_start=6, visible=False)
        self._buffer.connect("modified-changed", self._on_modified)
        path_line = Gtk.Box(margin_start=24, margin_end=24)
        path_line.append(self._path_label)
        path_line.append(self._dot)
        path_line.add_css_class("dim-label")
        self._mode = Gtk.Label(label="live")
        self._mode.add_css_class("dim-label")
        self._mode.set_cursor_from_name("pointer")
        click = Gtk.GestureClick()
        click.connect("pressed", self._next_mode)
        self._mode.add_controller(click)
        # The path is what gives way when the line at the left gets long.
        bottom_line = Gtk.CenterBox(shrink_center_last=False)
        bottom_line.set_start_widget(self._typing_line)
        bottom_line.set_center_widget(path_line)
        bottom_line.set_end_widget(self._mode)
        bottom_line.add_css_class("status")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        # As much room above the note as the bottom line takes below it. An empty line
        # with the same looks also follows the font.
        above = Gtk.Label(label=" ")
        above.add_css_class("status")
        box.append(above)
        # The panel has its own overlay, below the one for suggestions.
        note_area = Gtk.Overlay(child=scroller)
        overlay = Gtk.Overlay(child=note_area, vexpand=True)
        box.append(overlay)
        box.append(bottom_line)
        self.set_content(box)

        colors = theme_colors(view)
        scheme = source_scheme(colors)
        self._buffer.set_style_scheme(scheme)

        self._show_note(None, "", None)
        if path:
            self._open(path)
        font = Adw.StyleManager.get_default().get_monospace_font_name()
        monospace = _font_family(font)
        highlighter = CodeHighlighter(scheme)
        self._preview = LivePreview(view, colors, monospace, highlighter.highlight)
        view.set_colors(colors)
        self._caret.color = colors["accent"]
        view.preview = self._preview
        match_colors = {
            "match": {"background_rgba": faded(colors["accent"], 0.25)},
            "current": {
                "foreground_rgba": colors["background"],
                "background_rgba": colors["accent"],
            },
        }
        suggestion_list = SuggestionList(overlay, at_bottom=True)
        self._vim = Vim(
            view,
            {
                "w": self._save,
                "w!": lambda name: self._save(name, force=True),
                "wq": lambda name: self._save(name) and self.quit(),
                "x": lambda name: self._save(name) and self.quit(),
                "e": self._edit,
                "e!": lambda name: self._edit(name, force=True),
                "q": lambda _: self.quit(),
                "q!": lambda _: self.quit(force=True),
                # The same for now, with only one note open.
                "wa": lambda _: self._save(),
                "wqa": lambda _: self._save() and self.quit(),
                "xa": lambda _: self._save() and self.quit(),
                "qa": lambda _: self.quit(),
                "qa!": lambda _: self.quit(force=True),
                "live": lambda _: self._set_mode("live"),
                "read-only": lambda _: self._set_mode("read-only"),
                "readonly": lambda _: self._set_mode("read-only"),
                "source": lambda _: self._set_mode("source"),
                "retab": lambda _: self._retab(),
                "width": self._set_line_length,
                "hide": lambda _: self._preview.set_hide_marks(True),
                "dim": lambda _: self._preview.set_hide_marks(False),
            },
            self.show_status,
            self._preview.set_raw_anchor,
            match_colors,
            self._follow_link,
            self._go_back,
            self._preview.reveal,
            lambda: self.say("read-only (:live to edit)"),
            self._go_forward,
            suggestion_list,
            lambda typed: complete(typed, self._folder),
            {"\\": self._panel.show},
        )
        self._explorer = Explorer(
            self, folder, colors, scheme, match_colors, suggestion_list
        )
        self._panel.add(self._explorer)
        note_area.add_overlay(self._panel.widget)
        self.connect("notify::focus-widget", self._on_focus)
        self.connect("realize", self._on_realize)

        self._suggestions = Suggestions(
            view,
            overlay,
            lambda: self._vim.inserting,
            [Source(HEADING_LINK, REST_OF_LINK, ")", self._suggest_headings)],
        )

        # On the window, so it runs before the key reaches vim in the text.
        keys = Gtk.EventControllerKey.new()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._before_key)
        self.add_controller(keys)

        self.connect("close-request", self._on_close)
        self.show_status()
        view.grab_focus()

    # --- status line

    def _before_key(self, _controller, keyval, _keycode, state):
        self._preview.flush()
        if self._message:
            self.say("")
        if state & Gdk.ModifierType.CONTROL_MASK and keyval in ZOOM_KEYS:
            self._change_zoom(ZOOM_KEYS[keyval])
            return True
        if state & Gdk.ModifierType.CONTROL_MASK and self._change_side(keyval):
            return True
        if self._in_panel:
            return self._panel.tab.handle_key(keyval, state)
        if self._suggestions.handle_key(keyval, state):
            return True
        return self._vim.handle_key(keyval, state)

    # --- zoom

    def _change_zoom(self, step):
        zoom = self._panel.tab.zoom if self._in_panel else self._zoom
        zoom.change(step)
        self._set_column_width()
        self.say(f"text size {round(zoom.factor * 100)}%")

    def _set_column_width(self):
        # The column grows with the text, so lines keep about the same words.
        letters = self._line_length * LETTER_WIDTH * self._zoom.factor
        width = round(letters) + 2 * MARGIN
        self._column.set_maximum_size(width)
        # Otherwise it already gets narrower before the window is too small for it.
        self._column.set_tightening_threshold(width)

    def _set_line_length(self, typed):
        """:width 100 makes lines about that many characters long."""
        if typed:
            if not typed.isdecimal() or not 40 <= int(typed) <= 200:
                self.say("a number from 40 to 200, such as :width 100")
                return
            self._line_length = int(typed)
            self._set_column_width()
        self.say(f"about {self._line_length} characters per line")

    # --- messages

    def say(self, message):
        self._message = message
        self.show_status()

    def show_status(self):
        if self._message:
            text, remark, typing = self._message, "", False
        else:
            active = self._panel.tab if self._in_panel else self._vim
            (text, remark), typing = active.status, active.typing
        self._status.set_label(text)
        self._remark.set_label(remark)
        self._caret.set_visible(typing)
        # Full strength while typing there, quiet otherwise.
        if typing:
            self._typing_line.remove_css_class("dim-label")
        else:
            self._typing_line.add_css_class("dim-label")

    def _show_path(self):
        path = self._path
        self.set_title(path.name if path else "new note")
        if path and self._folder in path.parents:
            path = path.relative_to(self._folder)
        self._path_label.set_label(str(path or "new note"))

    def _on_modified(self, buffer):
        self._dot.set_visible(buffer.get_modified())
        if self._panel.tab:
            self._panel.tab.view.queue_draw()  # it has dots too

    # --- the panel

    @property
    def _in_panel(self):
        tab = self._panel.tab
        return tab is not None and self.get_focus() is tab.view

    def _change_side(self, keyval):
        """Ctrl+H and Ctrl+L, while vim has no other use for them."""
        active = self._panel.tab if self._in_panel else self._vim
        if keyval not in (Gdk.KEY_h, Gdk.KEY_l) or not active.ready:
            return False
        if keyval == Gdk.KEY_h:
            self._view.grab_focus()
        elif self._panel.visible:
            self._panel.show()
        return True

    def _on_realize(self, _window):
        def on_width(*_):
            GLib.idle_add(self._panel.fit)  # once everything has its new size

        self.get_surface().connect("notify::width", on_width)

    def _on_focus(self, *_):
        self._view.queue_draw()  # only the active side shows its current line
        self._panel.tab.view.queue_draw()
        self.show_status()

    def close_panel(self):
        self._view.grab_focus()
        self._panel.hide()

    @property
    def note_path(self):
        return self._path

    @property
    def note_changed(self):
        return self._buffer.get_modified()

    def save_note(self):
        return self._save()

    def open_note(self, path, force=False):
        """force drops unsaved changes, but only if the other note can be opened."""
        came_from = (self._path, self._cursor_offset())
        if not self._switch_to(path, force):
            return False
        if came_from[0] not in (None, path):
            self._history.append(came_from)
            self._undone.clear()
        return True

    def files_moved(self, relocate):
        """Keep up with notes that got another name or place."""
        for places in (self._history, self._undone):
            places[:] = [(path and relocate(path), at) for path, at in places]
        if self._path:
            self._path = relocate(self._path)
            self._show_path()

    # --- the file

    def _open(self, path):
        """Show a note, or start it if it doesn't exist yet. Returns False, and
        changes nothing, if that fails."""
        try:
            data = read(path)
            text = data.decode() if data is not None else ""
        except OSError as error:
            self.say(f"can't open {path.name}: {error.strerror}")
            return False
        except UnicodeDecodeError:
            self.say(f"can't open {path.name}: not a text file")
            return False
        self._show_note(path, text, data)
        if data is None:
            self.say(f"new note: {path.name}")
        return True

    def _show_note(self, path, text, data):
        # There is no way back to a note that never got a name.
        for places in (self._history, self._undone):
            places[:] = [place for place in places if place[0]]
        self._path, self._on_disk = path, data
        self._show_path()
        self._buffer.begin_irreversible_action()
        self._buffer.set_text(text)
        self._buffer.end_irreversible_action()
        self._buffer.set_modified(False)
        self._buffer.place_cursor(self._buffer.get_start_iter())
        self._panel.refresh()

    def _edit(self, name="", force=False):
        """:e opens a note by name. Without one, it reads this note again."""
        path = note_path(self._folder, name) if name else self._path
        if path is None:
            self.say("open what? :e name")
            return
        if self._buffer.get_modified() and not force:
            self.say("unsaved changes: :w first, or :e! to drop them")
            return
        came_from = (self._path, self._cursor_offset())
        if self._open(path) and came_from[0] not in (None, path):
            self._history.append(came_from)
            self._undone.clear()

    # --- links

    def _follow_link(self):
        """Returns False if there is no link here, so the key keeps its meaning."""
        link = self._preview.link_at_cursor()
        if link is None:
            return False
        target = link.target
        if re.match(r"(https?://|mailto:)", target):
            Gtk.UriLauncher.new(target).launch(self, None, None)
            return True
        if re.match(r"[a-z][a-z0-9+.-]*:", target, re.IGNORECASE):
            self.say(f"not opened: {target}")
            return True

        name, _, anchor = target.partition("#")
        path = self._path
        if name:
            path = note_path(path.parent if path else self._folder, unquote(name))
        came_from = (self._path, self._cursor_offset())
        if not self._switch_to(path):
            return True
        self._history.append(came_from)
        self._undone.clear()
        if anchor:
            # In another note, no heading comes before the link.
            after = came_from[1] if path == came_from[0] else 0
            offset = self._preview.find_heading(unquote(anchor), link.text, after)
            if offset is None:
                self.say(f"no heading for {link.text or anchor}")
            else:
                self._show_offset(offset)
        return True

    def _go_back(self):
        return self._travel(self._history, self._undone)

    def _go_forward(self):
        return self._travel(self._undone, self._history)

    def _travel(self, places, way_back):
        if not places:
            return False
        here = (self._path, self._cursor_offset())
        path, offset = places[-1]
        if self._switch_to(path):
            places.pop()
            if here[0] or path is None:
                way_back.append(here)
            self._show_offset(offset)
        return True

    def _switch_to(self, path, force=False):
        if path == self._path:
            return True
        if not path.is_file():
            broken = path.is_symlink()
            why = "a link to a file that is not there" if broken else "no such note"
            self.say(f"{why}: {path.name}")
            return False
        if self._buffer.get_modified() and not force:
            self.say("unsaved changes: :w first, or :e! to drop them")
            return False
        return self._open(path)

    def _suggest_headings(self):
        return [Suggestion(*anchor) for anchor in self._preview.anchors()]

    def _cursor_offset(self):
        insert = self._buffer.get_insert()
        return self._buffer.get_iter_at_mark(insert).get_offset()

    def _show_offset(self, offset):
        self._buffer.place_cursor(self._buffer.get_iter_at_offset(offset))
        self._view.scroll_to_mark(self._buffer.get_insert(), 0, True, 0, 0.2)

    def _set_mode(self, mode):
        self._view.set_editable(mode != "read-only")
        self._preview.set_mode(mode)
        self._mode.set_label(mode)

    def _next_mode(self, *_):
        """A click on the viewing mode. The keyboard stays where it is."""
        if self._vim.inserting:
            self._vim.cancel()  # there may be nothing to insert into any more
        place = VIEWING_MODES.index(self._preview.mode) + 1
        self._set_mode(VIEWING_MODES[place % len(VIEWING_MODES)])

    # --- editing

    def _retab(self):
        """Turn the tabs a note already has into spaces. One undo brings them back."""
        if not self._view.get_editable():
            self.say("read-only (:live to edit)")
            return
        text = self._buffer.get_text(*self._buffer.get_bounds(), True)
        tabs = [match.start() for match in re.finditer("\t", text)]
        self._buffer.begin_user_action()
        # From the end, so that the earlier positions stay right.
        for offset in reversed(tabs):
            line_start = text.rfind("\n", 0, offset) + 1
            column = len(text[line_start:offset].expandtabs(TAB_WIDTH))
            start = self._buffer.get_iter_at_offset(offset)
            end = self._buffer.get_iter_at_offset(offset + 1)
            self._buffer.delete(start, end)
            self._buffer.insert(start, " " * (TAB_WIDTH - column % TAB_WIDTH))
        self._buffer.end_user_action()
        self.say(f"tabs replaced: {len(tabs)}")

    # --- saving and closing

    def _save(self, name="", force=False):
        """:w, or :w name. That names a new note, or saves a copy of another one."""
        path = note_path(self._folder, name) if name else self._path
        if path is None:
            self.say("this note has no name yet: :w name")
            return False
        known = self._on_disk if path == self._path else None
        try:
            there = read(path)
            if not force and there is not None and there != known:
                why = "already exists" if known is None else "changed on disk"
                self.say(f"not saved: {path.name} {why} (:w! overwrites it)")
                return False
            start, end = self._buffer.get_bounds()
            # True: include hidden characters. Leaving them out would lose text.
            data = self._buffer.get_text(start, end, True).encode()
            write(path, data)
        except OSError as error:
            self.say(f"not saved: {error.strerror}")
            return False
        if self._path not in (None, path):
            self._panel.refresh()
            self.say(f"copy saved: {path.name}")
            return True
        if self._path is None:
            for places in (self._history, self._undone):
                places[:] = [(place[0] or path, place[1]) for place in places]
        self._path, self._on_disk = path, data
        self._show_path()
        self._buffer.set_modified(False)
        self._panel.refresh()
        self.say(f"saved: {path.name}" if name else "saved")
        return True

    def quit(self, force=False):
        if force:
            self._explorer.drop_changes()
            self._buffer.set_modified(False)
        # Later, because vim is still busy running this command.
        GLib.idle_add(self.close)

    def _on_close(self, _window):
        if self._buffer.get_modified():
            self.say("unsaved changes: :w to save, :q! to drop them")
            return True
        if self._explorer.has_changes:
            self._panel.show()
            self.say("unsaved changes here: :w to apply them, :qa! to drop them")
            return True
        return False


def _font_family(font_name):
    return Pango.FontDescription.from_string(font_name).get_family() or "Monospace"


def main():
    parser = argparse.ArgumentParser(prog="lull", description="A calm markdown editor.")
    parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="a note, or a folder to start a new note in (default: this folder)",
    )
    path = note_path(Path.cwd(), parser.parse_args().path)
    folder, note = (path, None) if path.is_dir() else (path.parent, path)
    if not folder.is_dir():
        parser.error(f"no such folder: {folder}")

    # Every window is its own process for now, so one can't take down the others.
    flags = Gio.ApplicationFlags.NON_UNIQUE
    app = Adw.Application(application_id=APP_ID, flags=flags)

    def activate(app):
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        Window(app, folder, note).present()

    app.connect("activate", activate)
    return app.run([])
