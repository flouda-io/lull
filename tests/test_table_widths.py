# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries how the columns of a table share the room. Run it with
python -m unittest tests/test_table_widths.py"""

import unittest

from lull.table_widths import fit

LONG = (2, 3, 9, 1, 2, 3, 7)  # 24 GiB (request) / 25 GiB (limit)
ROWS = [[LONG, (10, 10)], [(5,), (10, 10, 10)]]  # 33 and 32 wide


def widths(rows, room, least=0, columns=(0, 1)):
    return fit(rows, 1, room, least, columns)


class Fit(unittest.TestCase):
    def test_enough_room(self):
        self.assertEqual(widths(ROWS, 65), [33, 32])

    def test_one_column_wraps(self):
        self.assertEqual(widths(ROWS, 54), [33, 21])

    def test_both_wrap(self):
        self.assertEqual(widths(ROWS, 50), [25, 21])

    def test_narrower_without_another_line(self):
        self.assertEqual(widths(ROWS, 44), [21, 21])

    def test_empty_cells(self):
        self.assertEqual(widths([[(), (5, 5)], [(3,), ()]], 9), [3, 5])

    def test_not_narrower_than_the_least(self):
        self.assertIsNone(widths(ROWS, 50, least=26))

    def test_a_long_word_does_not_wrap(self):
        self.assertIsNone(widths([[(40,)]], 30, columns=(0,)))

    def test_only_some_columns(self):
        rows = [[(5, 5), (5, 5)]]
        self.assertEqual(widths(rows, 17, columns=(1,)), [11, 5])
        self.assertIsNone(widths(rows, 12, columns=(1,)))


if __name__ == "__main__":
    unittest.main()
