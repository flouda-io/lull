# SPDX-License-Identifier: GPL-3.0-or-later
"""The side panel: its width, its edge, showing and hiding it. What it shows are tabs.

It lies over the right side of the note, so that the text never moves for it.
"""

from gi.repository import Graphene, Gtk

WIDTH, SMALLEST_WIDTH = 300, 160
EDGE = 8  # how close to the edge the mouse can drag it


class Panel:
    """A tab has a widget, the text view in it, that view's zoom, and like Vim: status,
    typing, ready and handle_key. show() is for when it comes into sight, refresh() for
    when notes or files changed meanwhile."""

    def __init__(self):
        self.tab = None  # the one in sight
        self._width = WIDTH
        self._grabbed_at = 0  # how far from the edge the mouse holds it
        self._stack = Gtk.Stack()
        self.widget = Gtk.Overlay(
            child=self._stack,
            width_request=WIDTH,
            halign=Gtk.Align.END,
            visible=False,
        )
        self.widget.add_css_class("side")

        edge = Gtk.Box(width_request=EDGE, halign=Gtk.Align.START)
        edge.set_cursor_from_name("col-resize")
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag)
        edge.add_controller(drag)
        self.widget.add_overlay(edge)

    def add(self, tab):
        """The first one is in sight until show() gets another."""
        self._stack.add_child(tab.widget)
        if self.tab is None:
            self.tab = tab

    @property
    def visible(self):
        return self.widget.get_visible()

    def show(self, tab=None):
        """Open it, or only go there if it is open already. Without a tab, it is the
        last one again."""
        if tab:
            self.tab = tab
            self._stack.set_visible_child(tab.widget)
        self.fit()
        self.widget.set_visible(True)
        self.tab.view.grab_focus()
        self.tab.show()

    def hide(self):
        self.widget.set_visible(False)

    def refresh(self):
        if self.visible:
            self.tab.refresh()

    # --- the width

    def fit(self):
        """Take up to half of the window. In a wider one, the panel gets back the width
        it was given."""
        half = self.widget.get_parent().get_width() // 2
        if half:
            self.widget.set_size_request(min(self._width, half), -1)

    def _on_drag_begin(self, drag, _x, _y):
        self._grabbed_at = self.widget.get_width() - self._width_at_mouse(drag)

    def _on_drag(self, drag, _x, _y):
        width = round(self._width_at_mouse(drag) + self._grabbed_at)
        half = self.widget.get_parent().get_width() // 2
        self._width = max(SMALLEST_WIDTH, min(width, half))
        self.fit()

    def _width_at_mouse(self, drag):
        """From the mouse to the right side. Measured in the parent, because the edge
        itself moves along."""
        _, x, y = drag.get_point(None)
        parent = self.widget.get_parent()
        mouse = Graphene.Point().init(x, y)
        _, place = drag.get_widget().compute_point(parent, mouse)
        return parent.get_width() - place.x
