# SPDX-License-Identifier: GPL-3.0-or-later
"""The ":" line. Only vim.py uses this.

GtkSourceView has one too, but suggestions can't be put into that.
"""

from gi.repository import Gdk

from lull.typed_line import edit, is_escape


class CommandLine:
    """complete(typed) returns suggestions, which suggestion_list shows. run gets the
    finished command, with its colon. on_change updates the status."""

    def __init__(self, view, suggestion_list, complete, run, on_change, memory):
        self._view = view
        self._list = suggestion_list
        self._complete = complete
        self._run = run
        self._on_change = on_change
        self.typing = False
        self._typed = ""
        self._history = memory.commands
        self._history_place = 0

    @property
    def status(self):
        return f":{self._typed}", ""

    def begin(self):
        self.typing = True
        self._typed = ""
        self._history_place = len(self._history)
        self._view.set_typing_below(True)
        self._on_change()

    def type(self, keyval, char, ctrl, shift):
        if self._list.step(keyval, shift):
            return
        if is_escape(keyval, char, ctrl):
            self._end()
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._enter()
        elif keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            self._recall(-1 if keyval == Gdk.KEY_Up else 1)
        else:
            typed = edit(self._typed, keyval, char, ctrl)
            if typed is None:
                self._end()
            elif typed != self._typed:
                self._change(typed)

    def _change(self, typed):
        self._typed = typed
        self._list.show(self._complete(typed) if typed else [])
        self._on_change()

    def _recall(self, step):
        place = self._history_place + step
        if 0 <= place <= len(self._history):
            self._history_place = place
            self._typed = [*self._history, ""][place]
            self._on_change()  # without suggestions, or the arrows would go to them

    def _enter(self):
        chosen = self._list.chosen
        if chosen:
            if chosen.goes_on:
                self._change(chosen.text)
                return
            self._typed = chosen.text
        command = self._typed.strip()
        self._end()
        if command:
            if command in self._history:
                self._history.remove(command)
            self._history.append(command)
            self._run(f":{command}")

    def _end(self):
        self.typing = False
        self._list.hide()
        self._view.set_typing_below(False)
        self._on_change()
