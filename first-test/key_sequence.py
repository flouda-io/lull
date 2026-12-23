# SPDX-License-Identifier: GPL-3.0-or-later
"""Knows when a vim command is half typed. Only vim.py uses this.

GtkSourceView can't tell us: after the first y of yy it reports that nothing is
going on. Then we would take the p in yip for a paste.
"""

OPERATORS = "ydc<>="
G_OPERATORS = "uU~q?"  # after a g
NEED_ONE_MORE = "\"fFtTrm'`z[]"
MOTIONS_NEEDING_ONE_MORE = "iafFtTg'`[]"


class KeySequence:
    def __init__(self):
        self.reset()

    @property
    def waiting(self):
        return self._waiting_for is not None

    def reset(self):
        self.typed = ""  # the command so far, such as di
        self._waiting_for = None  # or "key", "g" (what follows one) or "motion"
        self._counting = False

    def feed(self, char, ctrl, visual):
        """True if this key belongs to a command that earlier keys began."""
        middle = self._waiting_for is not None
        if not char:
            return middle  # Shift and friends
        self.typed = self.typed + char if middle else char
        if ctrl or char == "\x1b":
            self.reset()
        elif char.isdigit() and self._waiting_for == "motion":
            if char == "0" and not self._counting:
                self.reset()  # y0
            else:
                self._counting = True  # y3w
        else:
            self._waiting_for = self._after(char, visual)
            self._counting = False
        return middle

    def _after(self, char, visual):
        if self._waiting_for == "key":
            return None
        if self._waiting_for == "g":
            return "motion" if char in G_OPERATORS and not visual else None
        if self._waiting_for == "motion":
            return "key" if char in MOTIONS_NEEDING_ONE_MORE else None
        if char == "g":
            return "g"
        if char in NEED_ONE_MORE or (visual and char in "ia"):
            return "key"
        return "motion" if char in OPERATORS and not visual else None
