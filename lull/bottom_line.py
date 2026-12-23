# SPDX-License-Identifier: GPL-3.0-or-later
"""The line below the note: vim's mode, messages and what is typed after ":" at the
left, the note's path in the middle, and the viewing mode at the right."""

from gi.repository import Gtk, Pango

from lull.note_view import Caret


class BottomLine:
    def __init__(self, on_mode_click):
        self._text = Gtk.Label(ellipsize=Pango.EllipsizeMode.START)
        self._caret = Caret()
        self._rest = Gtk.Label(ellipsize=Pango.EllipsizeMode.END)  # after the caret
        self._remark = Gtk.Label(margin_start=18)
        self._left = Gtk.Box()
        for part in (self._text, self._caret, self._rest, self._remark):
            self._left.append(part)

        # A long path loses its start, not the name of the note.
        self._path = Gtk.Label(ellipsize=Pango.EllipsizeMode.START)
        self._dot = Gtk.Label(label="•", margin_start=6, visible=False)
        middle = Gtk.Box(margin_start=24, margin_end=24)
        middle.append(self._path)
        middle.append(self._dot)
        middle.add_css_class("dim-label")

        self._mode = Gtk.Label(label="live")
        self._mode.add_css_class("dim-label")
        self._mode.set_cursor_from_name("pointer")
        click = Gtk.GestureClick()
        click.connect("pressed", lambda *_: on_mode_click())
        self._mode.add_controller(click)

        # The path is what gives way when the left side gets long.
        self.widget = Gtk.CenterBox(shrink_center_last=False)
        self.widget.set_start_widget(self._left)
        self.widget.set_center_widget(middle)
        self.widget.set_end_widget(self._mode)
        self.widget.add_css_class("status")

    def set_caret_color(self, color):
        self._caret.color = color

    def show(self, text, remark, typing, after_caret=0):
        """after_caret is how many letters of the text come after the caret."""
        caret = len(text) - after_caret
        self._text.set_label(text[:caret])
        self._rest.set_label(text[caret:])
        self._rest.set_visible(bool(after_caret))
        self._remark.set_label(remark)
        self._caret.set_visible(typing)
        # Full strength while typing there, quiet otherwise.
        if typing:
            self._left.remove_css_class("dim-label")
        else:
            self._left.add_css_class("dim-label")

    def show_path(self, path):
        self._path.set_label(path)

    def show_unsaved(self, unsaved):
        self._dot.set_visible(unsaved)

    def show_mode(self, mode):
        self._mode.set_label(mode)
