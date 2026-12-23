# SPDX-License-Identifier: GPL-3.0-or-later
"""The side panel: its width, its edge, showing and hiding it. What it shows are tabs.

It lies over the right side of the note, so that the text never moves for it.
"""

from gi.repository import Graphene, Gtk, Pango

from lull.note_view import MARGIN
from lull.zoom import Zoom

WIDTH, SMALLEST_WIDTH = 300, 160
EDGE = 8  # how close to the edge the mouse can drag it


class Panel:
    """A tab has a name, a widget, the text view in it, and like Vim: status, typing,
    ready and handle_key. show() is for when it comes into sight, refresh() for
    when notes or files changed meanwhile."""

    def __init__(self):
        self.tab = None  # the one in sight
        self._width = WIDTH
        self._grabbed_at = 0  # how far from the edge the mouse holds it
        self.zoom = Zoom("explorer", 1)
        self._tabs = []
        self._labels = []  # the names of the tabs, in a row at the top
        self._stack = Gtk.Stack(vexpand=True)
        self._names = Gtk.Box(spacing=12, margin_start=MARGIN, margin_end=MARGIN)
        self.zoom.add(self._names)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        # In there, the names give way when the panel gets too narrow for them.
        names = Gtk.ScrolledWindow(child=self._names)
        names.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.NEVER)
        content.append(names)
        content.append(self._stack)
        content.add_css_class("view")
        self.widget = Gtk.Overlay(
            child=content,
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
        self._tabs.append(tab)
        self._stack.add_child(tab.widget)
        self.zoom.add(tab.view)
        label = Gtk.Label(label=tab.name, ellipsize=Pango.EllipsizeMode.END)
        label.set_cursor_from_name("pointer")
        click = Gtk.GestureClick()
        click.connect("pressed", lambda *_: self.show(tab))
        label.add_controller(click)
        self._labels.append(label)
        self._names.append(label)
        self._bring_up(self.tab or tab)

    def _bring_up(self, tab):
        self.tab = tab
        self._stack.set_visible_child(tab.widget)
        for label, one in zip(self._labels, self._tabs, strict=True):
            label.set_css_classes(["accent"] if one is tab else ["dim-label"])

    def step(self, by):
        """Go to the next tab, or with -1 to the one before."""
        place = self._tabs.index(self.tab) + by
        self.show(self._tabs[place % len(self._tabs)])

    def choose(self, name):
        """The tab with this name is the one that show() opens."""
        for tab in self._tabs:
            if tab.name == name:
                self._bring_up(tab)

    @property
    def visible(self):
        return self.widget.get_visible()

    def show(self, tab=None):
        """Open it, or only go there if it is open already. Without a tab, it is the
        last one again."""
        if tab:
            self._bring_up(tab)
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

    @property
    def width(self):
        """What it was given, even while the window is too small for it."""
        return self._width

    @width.setter
    def width(self, width):
        self._width = max(SMALLEST_WIDTH, width)
        self.fit()

    def fit(self):
        """Take up to half of the window. In a wider one, the panel gets back the width
        it was given."""
        half = self.widget.get_parent().get_width() // 2
        width = min(self._width, half) if half else self._width  # or no size yet
        self.widget.set_size_request(width, -1)

    def _on_drag_begin(self, drag, _x, _y):
        self._grabbed_at = self.widget.get_width() - self._width_at_mouse(drag)

    def _on_drag(self, drag, _x, _y):
        width = round(self._width_at_mouse(drag) + self._grabbed_at)
        half = self.widget.get_parent().get_width() // 2
        self.width = min(width, half)

    def _width_at_mouse(self, drag):
        """From the mouse to the right side. Measured in the parent, because the edge
        itself moves along."""
        _, x, y = drag.get_point(None)
        parent = self.widget.get_parent()
        mouse = Graphene.Point().init(x, y)
        _, place = drag.get_widget().compute_point(parent, mouse)
        return parent.get_width() - place.x
