# SPDX-License-Identifier: GPL-3.0-or-later
"""Lull's first test: do vim keys feel right around hidden markdown marks?

    python first-test/main.py [note.md]

One window, one note. This is an experiment, not the app.
"""

import re
import sys
from pathlib import Path
from urllib.parse import unquote

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, GtkSource, Pango

from colors import (
    CodeHighlighter,
    faded,
    source_scheme,
    theme_colors,
)
from note_view import MARGIN, Caret, NoteView
from preview import LivePreview
from suggestions import Source, Suggestion, Suggestions
from vim import Vim

TEST_NOTES = Path(__file__).resolve().parent.parent / "test-notes"
DEFAULT_NOTE = TEST_NOTES / "drafts" / "selinux.md"

# Sizes and spacing only. Every color comes from the user's theme.
CSS = """
.status { margin: 6px 12px; }
/* note_view.py draws it instead. */
.note text selection { background: transparent; color: transparent; }
.suggestions {
  padding: 4px;
  border: 1px solid alpha(currentColor, 0.1);
  border-radius: 10px;
  background: @popover_bg_color;
  color: @popover_fg_color;
  box-shadow: 0 2px 8px @popover_shade_color;
}
.suggestions label { padding: 3px 10px; border-radius: 6px; }
.suggestions .chosen { background: alpha(currentColor, 0.12); }
"""
TEXT_SIZE = 1.15  # compared to the desktop's normal text
COLUMN_WIDTH = 760
TAB_WIDTH = 4  # in spaces, which is also what the Tab key types
SELECTION_STRENGTH = 0.3

# A link to a heading that is being typed: [text](#head
HEADING_LINK = re.compile(r"\]\(#(?P<typed>[^()]+)$")
REST_OF_LINK = re.compile(r"[^()\s]*\)")

# With Ctrl. The value is the zoom step, or 0 to go back to normal.
ZOOM_KEYS = {
    Gdk.KEY_equal: 1,
    Gdk.KEY_plus: 1,
    Gdk.KEY_KP_Add: 1,
    Gdk.KEY_minus: -1,
    Gdk.KEY_KP_Subtract: -1,
    Gdk.KEY_0: 0,
    Gdk.KEY_KP_0: 0,
}


class Window(Adw.ApplicationWindow):
    def __init__(self, app, path):
        super().__init__(application=app, title=path.name)
        self.set_default_size(900, 900)
        self._path = path
        self._on_disk = None  # the file as we last read or wrote it
        self._message = ""
        self._history = []  # where followed links came from: (path, offset)

        self._buffer = GtkSource.Buffer()
        self._buffer.set_highlight_syntax(False)
        self._buffer.set_highlight_matching_brackets(False)
        self._view = view = NoteView(buffer=self._buffer)
        view.add_css_class("note")
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        # All the spacing goes above lines. Any gap below a line with hidden text can
        # crash GTK when drawing or clicking there (GTK issue 8346, still in 4.24.2).
        view.set_pixels_above_lines(6)
        view.set_pixels_below_lines(0)
        view.set_pixels_inside_wrap(4)
        view.set_left_margin(MARGIN)
        view.set_right_margin(MARGIN)
        view.set_top_margin(48)
        view.set_tab_width(TAB_WIDTH)
        view.set_indent_width(TAB_WIDTH)
        view.set_insert_spaces_instead_of_tabs(True)

        self._column = Adw.ClampScrollable(child=view)
        self._zoom = 0
        self._zoom_css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            self.get_display(),
            self._zoom_css,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        self._apply_zoom()

        scroller = Gtk.ScrolledWindow(child=self._column)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.add_css_class("view")

        self._status = Gtk.Label(ellipsize=Pango.EllipsizeMode.START)
        self._caret = Caret()
        self._remark = Gtk.Label(margin_start=18)
        self._bottom_line = Gtk.Box()
        self._bottom_line.add_css_class("status")
        self._mode = Gtk.Label(hexpand=True, halign=Gtk.Align.END)
        for part in (self._status, self._caret, self._remark, self._mode):
            self._bottom_line.append(part)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        overlay = Gtk.Overlay(child=scroller, vexpand=True)
        box.append(overlay)
        box.append(self._bottom_line)
        self.set_content(box)

        colors = theme_colors(view)
        scheme = source_scheme(colors)
        self._buffer.set_style_scheme(scheme)

        self._load(path)
        font = Adw.StyleManager.get_default().get_monospace_font_name()
        monospace = _font_family(font)
        highlighter = CodeHighlighter(scheme)
        self._preview = LivePreview(view, colors, monospace, highlighter.highlight)
        view.colors = colors
        selected = faded(colors["selection"], SELECTION_STRENGTH)
        view.highlight_colors = {
            "selection": selected,
            "block": selected,
            "yank": faded(colors["accent"], 0.25),
        }
        self._caret.color = colors["accent"]
        view.preview = self._preview
        self._vim = Vim(
            view,
            {
                "w": lambda _: self._save(),
                "w!": lambda _: self._save(force=True),
                "wq": lambda _: self._save() and self._quit(),
                "q": lambda _: self._quit(),
                "q!": lambda _: self._quit(force=True),
                # The same for now, with only one note open.
                "wa": lambda _: self._save(),
                "wqa": lambda _: self._save() and self._quit(),
                "xa": lambda _: self._save() and self._quit(),
                "qa": lambda _: self._quit(),
                "qa!": lambda _: self._quit(force=True),
                "normal": lambda _: self._set_mode("normal"),
                "read-only": lambda _: self._set_mode("read-only"),
                "readonly": lambda _: self._set_mode("read-only"),
                "source": lambda _: self._set_mode("source"),
                "retab": lambda _: self._retab(),
                "hide": lambda _: self._preview.set_hide_marks(True),
                "dim": lambda _: self._preview.set_hide_marks(False),
            },
            self._show_status,
            self._preview.set_raw_anchor,
            {
                "match": {"background_rgba": faded(colors["accent"], 0.25)},
                "current": {
                    "foreground_rgba": colors["background"],
                    "background_rgba": colors["accent"],
                },
            },
            self._follow_link,
            self._go_back,
            self._preview.reveal,
            lambda: self._say("read-only (:normal to edit)"),
        )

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
        self._show_status()
        view.grab_focus()

    # --- status line

    def _before_key(self, _controller, keyval, _keycode, state):
        self._preview.flush()
        if self._message:
            self._say("")
        if state & Gdk.ModifierType.CONTROL_MASK and keyval in ZOOM_KEYS:
            self._change_zoom(ZOOM_KEYS[keyval])
            return True
        if self._suggestions.handle_key(keyval, state):
            return True
        return self._vim.handle_key(keyval, state)

    # --- zoom

    def _change_zoom(self, step):
        self._zoom = max(-4, min(self._zoom + step, 15)) if step else 0
        self._apply_zoom()
        self._say(f"text size {100 + self._zoom * 10}%")

    def _apply_zoom(self):
        factor = 1 + self._zoom / 10
        size = TEXT_SIZE * factor
        self._zoom_css.load_from_string(f".note {{ font-size: {size:.3f}em; }}")
        # The column grows with the text, so lines keep about the same words.
        self._column.set_maximum_size(round(COLUMN_WIDTH * factor))

    # --- messages

    def _say(self, message):
        self._message = message
        self._show_status()

    def _show_status(self):
        if self._message:
            text, remark, typing = self._message, "", False
        else:
            (text, remark), typing = self._vim.status, self._vim.typing
        self._status.set_label(text)
        self._remark.set_label(remark)
        self._caret.set_visible(typing)
        # Full strength while typing there, quiet otherwise.
        if typing:
            self._bottom_line.remove_css_class("dim-label")
        else:
            self._bottom_line.add_css_class("dim-label")

    # --- the file

    def _load(self, path):
        """Show a note. Returns False, and changes nothing, if that fails."""
        try:
            data = path.read_bytes()
            text = data.decode()
        except OSError as error:
            self._say(f"can't open {path.name}: {error.strerror}")
            return False
        except UnicodeDecodeError:
            self._say(f"can't open {path.name}: not a text file")
            return False
        self._path, self._on_disk = path, data
        self.set_title(path.name)
        self._buffer.begin_irreversible_action()
        self._buffer.set_text(text)
        self._buffer.end_irreversible_action()
        self._buffer.set_modified(False)
        self._buffer.place_cursor(self._buffer.get_start_iter())
        return True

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
            self._say(f"not opened: {target}")
            return True

        name, _, anchor = target.partition("#")
        path = self._path
        if name:
            path = (self._path.parent / unquote(name)).resolve()
            if not path.suffix:
                path = path.with_suffix(".md")
        came_from = (self._path, self._cursor_offset())
        if not self._switch_to(path):
            return True
        self._history.append(came_from)
        if anchor:
            # In another note, no heading comes before the link.
            after = came_from[1] if path == came_from[0] else 0
            offset = self._preview.find_heading(unquote(anchor), link.text, after)
            if offset is None:
                self._say(f"no heading for {link.text or anchor}")
            else:
                self._show_offset(offset)
        return True

    def _go_back(self):
        if not self._history:
            return False
        path, offset = self._history[-1]
        if self._switch_to(path):
            self._history.pop()
            self._show_offset(offset)
        return True

    def _switch_to(self, path):
        if path == self._path:
            return True
        if not path.is_file():
            self._say(f"no such note: {path.name}")
            return False
        if self._buffer.get_modified():
            self._say("unsaved changes: :w before opening another note")
            return False
        return self._load(path)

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
        self._mode.set_label("" if mode == "normal" else mode)

    # --- editing

    def _retab(self):
        """Turn the tabs a note already has into spaces. One undo brings them back."""
        if not self._view.get_editable():
            self._say("read-only (:normal to edit)")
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
        self._say(f"tabs replaced: {len(tabs)}")

    # --- saving and closing

    def _save(self, force=False):
        if not self._path.is_relative_to(TEST_NOTES):
            self._say("not saved: this test only writes inside test-notes")
            return False
        try:
            if not force and self._path.read_bytes() != self._on_disk:
                self._say("not saved: the file changed on disk (:w! overwrites it)")
                return False
            start, end = self._buffer.get_bounds()
            # True: include hidden characters. Leaving them out would lose text.
            data = self._buffer.get_text(start, end, True).encode()
            self._path.write_bytes(data)
        except OSError as error:
            self._say(f"not saved: {error.strerror}")
            return False
        self._on_disk = data
        self._buffer.set_modified(False)
        self._say("saved")
        return True

    def _quit(self, force=False):
        if force:
            self._buffer.set_modified(False)
        # Later, because vim is still busy running this command.
        GLib.idle_add(self.close)

    def _on_close(self, _window):
        if self._buffer.get_modified():
            self._say("unsaved changes: :w to save, :q! to drop them")
            return True
        return False


def _font_family(font_name):
    return Pango.FontDescription.from_string(font_name).get_family() or "Monospace"


def main():
    path = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_NOTE
    if not path.is_file():
        sys.exit(f"no such note: {path}")

    # No app ID yet: net.flouda.Lull still needs a yes.
    app = Adw.Application(flags=Gio.ApplicationFlags.NON_UNIQUE)

    def activate(app):
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        Window(app, path).present()

    app.connect("activate", activate)
    app.run([])


main()
