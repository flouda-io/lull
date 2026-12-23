# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries typing in the bottom line, and what is remembered of it. Run it with
python -m unittest tests/test_typed.py"""

import unittest

import gi

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk

from lull.typed_line import CHANGED, ENDED, MOVED, TypedLine
from lull.vim_memory import MOST, VimMemory


class Typing(unittest.TestCase):
    def setUp(self):
        self.line = TypedLine()

    def press(self, *keys, ctrl=False):
        """Names of keys, or single letters. Returns what the last one did."""
        done = None
        for key in keys:
            keyval = Gdk.keyval_from_name(key)
            code = Gdk.keyval_to_unicode(keyval)
            done = self.line.key(keyval, chr(code) if code else "", ctrl)
        return done

    def shown(self):
        text, after = self.line.text, self.line.after_caret
        return f"{text[: len(text) - after]}|{text[len(text) - after :]}"

    def test_fixing_a_letter(self):
        self.press("w", "x", "d")
        self.assertEqual(self.press("Left"), MOVED)
        self.assertEqual(self.press("BackSpace", "i"), CHANGED)
        self.assertEqual(self.shown(), "wi|d")
        self.press("Home", "Delete")
        self.assertEqual(self.shown(), "|id")
        self.press("End")
        self.assertEqual(self.shown(), "id|")

    def test_ends(self):
        self.assertIsNone(self.press("Left"))
        self.assertIsNone(self.press("Right"))
        self.press("a", "Left")
        self.assertIsNone(self.press("BackSpace"))  # there is still text after it
        self.press("Delete")
        self.assertEqual(self.press("BackSpace"), ENDED)

    def test_deleting_words(self):
        self.line.set("e some name")
        self.press("BackSpace", ctrl=True)
        self.assertEqual(self.shown(), "e some |")
        self.press("Home")
        self.press("Delete", ctrl=True)
        self.assertEqual(self.shown(), "| some ")

    def test_words(self):
        self.line.set("e some name")
        self.press("Left", "Left", ctrl=True)
        self.assertEqual(self.shown(), "e |some name")
        self.press("Right", ctrl=True)
        self.assertEqual(self.shown(), "e some| name")
        self.press("w", ctrl=True)
        self.assertEqual(self.shown(), "e | name")
        self.press("u", ctrl=True)
        self.assertEqual(self.shown(), "| name")


class Earlier(unittest.TestCase):
    def test_each_only_once(self):
        memory = VimMemory()
        for command in ("w", "width 100", "w"):
            memory.add_command(command)
        self.assertEqual(memory.commands, ["width 100", "w"])
        self.assertEqual(memory.searches, [])

    def test_has_a_limit(self):
        memory = VimMemory()
        for number in range(MOST + 5):
            memory.add_search(str(number))
        self.assertEqual(len(memory.searches), MOST)
        self.assertEqual(memory.searches[-1], str(MOST + 4))

    def test_vaults_stay_apart(self):
        memory = VimMemory()
        commands = memory.commands  # as the ":" line holds on to it
        memory.add_command("w")
        memory.add_search("secret")
        memory.change_vault(["q"], [])
        self.assertEqual((commands, memory.searches), (["q"], []))
        self.assertIsNone(memory.pattern)


if __name__ == "__main__":
    unittest.main()
