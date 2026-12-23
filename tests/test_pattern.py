# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries what a typed search finds. Run it with
python -m unittest tests/test_pattern.py"""

import unittest

from lull.pattern import compile_pattern

TEXT = "Cat cat CAT Çay çay foo(x"


class Patterns(unittest.TestCase):
    def found(self, typed):
        return compile_pattern(typed).findall(TEXT)

    def test_small_letters_find_everything(self):
        self.assertEqual(self.found("cat"), ["Cat", "cat", "CAT"])
        self.assertEqual(self.found("çay"), ["Çay", "çay"])
        self.assertEqual(self.found("cat|çay"), ["Cat", "cat", "CAT", "Çay", "çay"])

    def test_a_capital_letter_counts(self):
        self.assertEqual(self.found("Cat"), ["Cat"])
        self.assertEqual(self.found("Cat|çay"), ["Cat", "çay"])

    def test_capitals_that_are_no_letters(self):
        self.assertEqual(self.found(r"\bcat\W"), ["Cat ", "cat ", "CAT "])
        self.assertEqual(self.found(r"(?P<name>cat)"), ["Cat", "cat", "CAT"])

    def test_wishes(self):
        self.assertEqual(self.found(r"cat\C"), ["cat"])
        self.assertEqual(self.found(r"\cCAT"), ["Cat", "cat", "CAT"])

    def test_half_typed(self):
        self.assertEqual(self.found("FOO("), [])
        self.assertEqual(self.found("foo("), ["foo("])
        self.assertIsNone(compile_pattern(""))
        self.assertIsNone(compile_pattern(r"\c"))


if __name__ == "__main__":
    unittest.main()
