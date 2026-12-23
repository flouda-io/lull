# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries where u and Ctrl+R go in the versions of a note. Run it with
python -m unittest tests/test_undo.py"""

import unittest

from lull.files import fingerprint
from lull.undo import base_after, find, find_newer
from lull.version_tree import Aside
from lull.versions import EMPTY, Tree, Version


def tree(*parents):
    """The version at each place has this parent, and its number as its text."""
    versions = [
        Version(number, parent, 0, fingerprint(str(number).encode()))
        for number, parent in enumerate(parents)
    ]
    return Tree(versions, len(versions) - 1)


# 0 - 1 - 2
#      \- 3 - 4
BRANCHED = tree(None, 0, 1, 1, 3)


class Find(unittest.TestCase):
    def test_by_text(self):
        self.assertEqual(find(BRANCHED, "3").number, 3)
        self.assertIsNone(find(BRANCHED, "other"))
        self.assertIsNone(find(EMPTY, "0"))


class Newer(unittest.TestCase):
    def newer(self, number, *asides):
        found = find_newer(BRANCHED, number, asides)
        return found.number if isinstance(found, Version) else found

    def test_along_the_latest_branch(self):
        self.assertEqual([self.newer(i) for i in range(5)], [1, 3, None, 4, None])

    def test_an_aside_is_the_latest(self):
        aside = Aside("text", 2)
        self.assertEqual([self.newer(i, aside) for i in range(3)], [1, 2, aside])

    def test_the_first_aside_counts(self):
        self.assertEqual(self.newer(1, Aside("a", 4), Aside("b", 2)), 3)

    def test_an_aside_somewhere_else(self):
        for base in (0, None, 99):
            self.assertEqual(self.newer(1, Aside("text", base)), 3)


class Base(unittest.TestCase):
    def after(self, before, after, back, asides=(), base=4):
        return base_after(BRANCHED, base, asides, before, after, back)

    def test_arriving_at_a_version(self):
        self.assertEqual(self.after("4 and more", "4", True), 4)
        self.assertEqual(self.after("almost 4", "4", False, base=3), 4)

    def test_going_back_past_a_version(self):
        self.assertEqual(self.after("4", "almost 4", True), 3)

    def test_going_forward_from_a_version(self):
        self.assertEqual(self.after("3", "almost 4", False, base=3), 3)

    def test_between_edits(self):
        self.assertEqual(self.after("4 and more", "4 and", True), 4)

    def test_past_the_oldest(self):
        self.assertEqual(self.after("0", "before", True, base=0), 0)

    def test_back_to_an_aside(self):
        self.assertEqual(self.after("2", "text", True, [Aside("text", 4)], base=2), 4)


if __name__ == "__main__":
    unittest.main()
