# SPDX-License-Identifier: GPL-3.0-or-later
"""The ":" line. Only vim.py uses this.

GtkSourceView has one too, but suggestions can't be put into that.
"""

from gi.repository import Gdk

from lull.typed_line import CHANGED, ENDED, MOVED, TypedLine, is_escape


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
        self._line = TypedLine()
        self._memory = memory
        self._history = memory.commands
        self._history_place = 0

    @property
    def status(self):
        return f":{self._line.text}", ""

    @property
    def after_caret(self):
        return self._line.after_caret

    def begin(self):
        self.typing = True
        self._line.set("")
        self._history_place = len(self._history)
        self._view.set_typing_below(True)
        self._suggest()
        self._on_change()

    def type(self, keyval, char, ctrl, shift):
        if keyval == Gdk.KEY_Up and not self._list.chosen:
            self._recall(-1)  # as long as nothing is chosen in the list
            return
        if self._list.step(keyval, shift):
            return
        if is_escape(keyval, char, ctrl):
            self._end()
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._enter()
        elif keyval == Gdk.KEY_Down:
            self._recall(1)
        else:
            done = self._line.key(keyval, char, ctrl)
            if done == ENDED:
                self._end()
            elif done == CHANGED:
                self._change()
            elif done == MOVED:
                self._on_change()

    def _change(self):
        self._suggest()
        self._on_change()

    def _suggest(self):
        """Before anything is typed no command is chosen, so Enter can't run one."""
        typed = self._line.text
        self._list.show(self._complete(typed), choose=bool(typed))

    def _recall(self, step):
        place = self._history_place + step
        if 0 <= place <= len(self._history):
            self._history_place = place
            self._line.set([*self._history, ""][place])
            if self._line.text:
                self._list.hide()  # or the arrows would go to it
            else:
                self._suggest()
            self._on_change()

    def _enter(self):
        chosen = self._list.chosen
        if chosen:
            if chosen.goes_on:
                self._line.set(chosen.text)
                self._change()
                return
            self._line.set(chosen.text)
        command = self._line.text.strip()
        self._end()
        if command:
            self._memory.add_command(command)
            self._run(f":{command}")

    def _end(self):
        self.typing = False
        self._list.hide()
        self._view.set_typing_below(False)
        self._on_change()
