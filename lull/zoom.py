# SPDX-License-Identifier: GPL-3.0-or-later
"""The text size of all views with the same CSS class."""

from gi.repository import Gdk, Gtk

# With Ctrl. The value is the step, or 0 to go back to normal.
KEYS = {
    Gdk.KEY_equal: 1,
    Gdk.KEY_plus: 1,
    Gdk.KEY_KP_Add: 1,
    Gdk.KEY_minus: -1,
    Gdk.KEY_KP_Subtract: -1,
    Gdk.KEY_0: 0,
    Gdk.KEY_KP_0: 0,
}
SMALLEST, BIGGEST = -4, 15


class Zoom:
    def __init__(self, css_class, size):
        """size is the normal one, compared to the desktop's normal text."""
        self._css_class = css_class
        self._size = size
        self._steps = 0
        self._css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            self._css,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        self._apply()

    def add(self, widget):
        widget.add_css_class(self._css_class)

    @property
    def factor(self):
        return 1 + self._steps / 10

    @property
    def steps(self):
        """How far it is from the normal size."""
        return self._steps

    @steps.setter
    def steps(self, steps):
        self._steps = max(SMALLEST, min(steps, BIGGEST))
        self._apply()

    def change(self, step):
        self.steps = self._steps + step if step else 0

    def _apply(self):
        size = self._size * self.factor
        self._css.load_from_string(f".{self._css_class} {{ font-size: {size:.3f}em; }}")
