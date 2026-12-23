# SPDX-License-Identifier: GPL-3.0-or-later
"""Editing keys for text typed in the bottom line: a search or a ":" command."""

import re

from gi.repository import Gdk


def is_escape(keyval, char, ctrl):
    return keyval == Gdk.KEY_Escape or (ctrl and char in ("[", "c"))


def edit(text, keyval, char, ctrl):
    """The text after a key, or None if the key ends the typing: Backspace in an
    empty line."""
    if keyval == Gdk.KEY_BackSpace or (ctrl and char == "h"):
        return text[:-1] if text else None
    if ctrl and char == "u":
        return ""
    if ctrl and char == "w":
        return re.sub(r"(\w+|[^\w\s]+|)\s*$", "", text, count=1)
    if not ctrl and char and char.isprintable():
        return text + char
    return text
