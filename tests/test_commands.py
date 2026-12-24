# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries :help, with a window that only has what that needs. Run it with
python -m unittest tests/test_commands.py"""

import unittest
from pathlib import Path
from unittest.mock import patch

from lull import commands


class Note:
    path = None
    text = ""

    def fill(self, text, data):
        self.text, self.data = text, data


class Window:
    def __init__(self):
        self.open_notes, self.note, self.said = [], None, []

    def __getattr__(self, _name):
        """What the other commands need is None."""

    def new_note(self):
        self.open_notes.append(Note())
        return self.open_notes[-1]

    def go_to_note(self, note):
        self.note = note

    def say(self, text):
        self.said.append(text)


class Help(unittest.TestCase):
    def setUp(self):
        self.window = Window()
        self.help = commands.note_commands(self.window)["help"]

    def test_shows_the_readme(self):
        self.help("")
        self.assertTrue(self.window.note.text.startswith("# Lull\n"))
        self.assertIsNone(self.window.note.data)  # there is no file of it

    def test_only_opens_another_once_it_was_edited(self):
        self.help("")
        self.help("")
        self.assertEqual(len(self.window.open_notes), 1)
        self.window.note.text += "mine"
        self.help("")
        self.assertEqual(len(self.window.open_notes), 2)

    def test_says_when_it_is_missing(self):
        with patch.object(commands, "HELP", Path("/gone/README.md")):
            self.help("")
        self.assertEqual(self.window.said, ["can't read /gone/README.md"])
        self.assertEqual(self.window.open_notes, [])


if __name__ == "__main__":
    unittest.main()
