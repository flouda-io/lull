# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries the history of a note, in a temporary folder. Run it with
python -m unittest tests/test_versions.py"""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lull.versions import EMPTY, Damaged, Versions


class History(unittest.TestCase):
    def setUp(self):
        self.place = Path(tempfile.mkdtemp(prefix="lull-test-")) / "plan.md"
        self.addCleanup(shutil.rmtree, self.place.parent)
        self.versions = Versions(self.place)

    def record(self, *texts):
        for text in texts:
            self.versions.record(text.encode())

    def shape(self):
        """The number and parent of each, and the current one."""
        tree = self.versions.load()
        return [(one.number, one.parent) for one in tree.versions], tree.current

    def texts(self):
        load = self.versions.load()
        return [self.versions.data(one).decode() for one in load.versions]

    def test_nothing_yet(self):
        self.assertEqual(self.versions.load(), EMPTY)
        self.assertFalse(self.place.exists())

    def test_a_new_note_starts_at_1(self):
        self.record("a", "b\r\nçay", "")
        self.assertEqual(self.shape(), ([(1, None), (2, 1), (3, 2)], 3))
        self.assertEqual(self.texts(), ["a", "b\r\nçay", ""])

    def test_the_original_is_0(self):
        self.versions.record(b"old", when=1234.5, original=True)
        self.record("new")
        self.assertEqual(self.shape(), ([(0, None), (1, 0)], 1))
        self.assertEqual(self.versions.load().versions[0].when, 1234)
        self.versions.record(b"from elsewhere", original=True)  # only the first is 0
        self.assertEqual(self.shape()[1], 2)

    def test_nothing_changed(self):
        self.record("a", "a")
        self.assertEqual(self.shape(), ([(1, None)], 1))

    def test_going_on_from_an_earlier_one_makes_a_branch(self):
        self.record("a", "b", "a")
        self.assertEqual(self.shape(), ([(1, None), (2, 1)], 1))
        self.record("c")
        self.assertEqual(self.shape(), ([(1, None), (2, 1), (3, 1)], 3))

    def test_made_from_an_earlier_one(self):
        self.record("a", "b", "c")
        self.versions.record(b"d", base=1)
        self.versions.record(b"e", base=99)  # there is no such version
        self.assertEqual(self.shape()[0][3:], [(4, 1), (5, 4)])

    def test_text_that_was_never_written(self):
        self.versions.record(b"one")
        self.versions.record(b"two")
        self.versions.record_unwritten(b"aside", 1)
        self.versions.record_unwritten(b"another")
        self.versions.record_unwritten(b"one")  # it is there already
        tree = self.versions.load()
        found = [(one.number, one.parent) for one in tree.versions]
        self.assertEqual(found, [(1, None), (2, 1), (3, 1), (4, 2)])
        self.assertEqual(tree.current, 2)
        self.assertEqual(self.versions.text(tree.versions[2]), "aside")

    def test_the_oldest_go_first(self):
        with patch("lull.versions.MOST", 3):
            self.record("a", "b", "c", "d")
            self.assertEqual(self.shape(), ([(2, None), (3, 2), (4, 3)], 4))
            self.assertEqual(self.texts(), ["b", "c", "d"])
            self.record("b", "e")  # a branch from the oldest one
            self.assertEqual(self.shape(), ([(3, None), (4, 3), (5, None)], 5))
        self.assertEqual(len(list(self.place.glob("versions/*.gz"))), 3)

    def test_damaged_version(self):
        self.record("a", "b")
        file = self.place / "versions" / "1.md.gz"
        first, second = self.versions.load().versions
        for damage in (b"", b"nonsense", file.read_bytes()[:-9]):
            file.write_bytes(damage)
            with self.assertRaises(OSError):
                self.versions.data(first)
        shutil.copy(self.place / "versions" / "2.md.gz", file)
        with self.assertRaises(OSError):
            self.versions.data(first)
        self.assertEqual(self.versions.data(second), b"b")

    def test_damaged_tree_is_put_aside(self):
        self.record("a")
        for damage in ("{", "[]", '{"versions": [], "current": 1}'):
            (self.place / "versions" / "tree.json").write_text(damage)
            with self.assertRaises(Damaged) as caught:
                self.versions.load()
            self.assertTrue((Path(str(caught.exception)) / "1.md.gz").exists())
            self.assertEqual(self.versions.load(), EMPTY)
            self.record("a")
        self.versions.clear()
        self.assertEqual(list(self.place.glob("versions*")), [])

    def test_clear(self):
        self.record("a", "b")
        self.versions.clear()
        self.assertEqual(self.versions.load(), EMPTY)
        self.versions.clear()
        self.record("c")
        self.assertEqual(self.shape(), ([(1, None)], 1))


if __name__ == "__main__":
    unittest.main()
