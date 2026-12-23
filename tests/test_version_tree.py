# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries how the tree of versions is laid out. Run it with
python -m unittest tests/test_version_tree.py"""

import time
import unittest

from lull.version_tree import Lanes, age, lay_out

NOW = time.mktime((2026, 12, 24, 15, 0, 0, 0, 0, -1))


def draw(*nodes):
    """The rows as text: * for the dot, | for what passes, / for what joins."""
    drawn = []
    for row in lay_out(nodes):
        signs = {lane: "|" for lane in row.passing}
        signs.update({lane: "/" for lane in row.joining})
        signs[row.lane] = "*"
        drawn.append("".join(signs.get(i, " ") for i in range(max(signs) + 1)))
    return drawn


class Tree(unittest.TestCase):
    def test_nothing(self):
        self.assertEqual(lay_out([]), [])

    def test_one_after_the_other(self):
        self.assertEqual(
            lay_out([(2, 1), (1, 0), (0, None)]),
            [Lanes(0, [], [], True), Lanes(0, [], [0], True), Lanes(0, [], [0], False)],
        )

    def test_a_branch(self):
        self.assertEqual(
            draw((3, 1), (2, 1), (1, 0), (0, None)), ["*", "|*", "*/", "*"]
        )

    def test_a_branch_of_a_branch(self):
        self.assertEqual(
            draw((5, 2), (4, 1), (3, 2), (2, 1), (1, None)),
            ["*", "|*", "||*", "*|/", "*/"],
        )

    def test_a_lane_is_used_again(self):
        self.assertEqual(
            draw((6, 4), (5, 4), (4, 1), (3, 1), (1, None)),
            ["*", "|*", "*/", "|*", "*/"],
        )

    def test_parent_that_is_gone(self):
        rows = lay_out([(3, 9), (2, None)])
        self.assertEqual([row.goes_on for row in rows], [False, False])
        self.assertEqual([row.lane for row in rows], [0, 0])

    def test_unwritten_text_on_top(self):
        self.assertEqual(draw((-1, 1), (2, 1), (1, None)), ["*", "|*", "*/"])


class Ages(unittest.TestCase):
    def test_ages(self):
        for seconds, text in (
            (-5, "just now"),
            (59, "just now"),
            (60, "1 min ago"),
            (3599, "59 min ago"),
            (3600, "1 h ago"),
            (86399, "23 h ago"),
        ):
            self.assertEqual(age(NOW - seconds, NOW), text)

    def test_dates(self):
        self.assertIn("15:00", age(NOW - 2 * 86400, NOW))
        self.assertNotIn("2026", age(NOW - 2 * 86400, NOW))
        self.assertIn("2025", age(NOW - 365 * 86400, NOW))


if __name__ == "__main__":
    unittest.main()
