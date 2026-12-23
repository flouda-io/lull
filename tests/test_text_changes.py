# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries how a new version of a text is taken over. Run it with
python -m unittest tests/test_text_changes.py"""

import unittest

from lull.text_changes import MOST_COMPARED, find_changes, moved

LONG = "".join(f"line {number}\n" for number in range(MOST_COMPARED + 10))
PAIRS = (
    ("", ""),
    ("", "new\n"),
    ("old\n", ""),
    ("a\nb\nc\n", "a\nb\nc\n"),
    ("a\nb\nc\n", "x\na\nb\nc\n"),
    ("a\nb\nc\nd\ne\n", "a\nB\nc\nD\ne\nf"),
    ("a\na\na\n", "a\na\n"),
    ("ä\r\nö\r\n", "ä\r\nü\r\nö\r\n"),
    ("no end", "no end\n"),
    (LONG, LONG.replace("line", "row")),
)


def change(text, changes):
    for start, end, new in reversed(changes):
        text = text[:start] + new + text[end:]
    return text


class TextChanges(unittest.TestCase):
    def test_leads_to_the_new_text(self):
        for old, new in PAIRS:
            with self.subTest(old=old[:20], new=new[:20]):
                self.assertEqual(change(old, find_changes(old, new)), new)

    def test_places_stay_inside_the_new_text(self):
        for old, new in PAIRS[:-1]:
            changes = find_changes(old, new)
            for offset in range(len(old) + 1):
                self.assertIn(moved(offset, changes), range(len(new) + 1))

    def test_cursor_stays_on_its_line(self):
        old, new = "one\ntwo\nthree\nfour\n", "zero\none\nTWO!\nthree\nfour\n"
        changes = find_changes(old, new)
        for word in ("one", "three", "four"):
            self.assertEqual(moved(old.index(word), changes), new.index(word))
        self.assertEqual(moved(old.index("two") + 1, changes), new.index("TWO!") + 1)


if __name__ == "__main__":
    unittest.main()
