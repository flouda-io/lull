# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries what the Recent tab remembers. Run it with
python -m unittest tests/test_edited.py"""

import unittest
from pathlib import Path
from types import SimpleNamespace

from lull.edited import MOST, EditedNotes


def note(name, path=None):
    return SimpleNamespace(id=name, path=Path(path) if path else None)


class Remembering(unittest.TestCase):
    def setUp(self):
        self.edited = EditedNotes()
        self.plan, self.ideas = note("1", "/n/plan.md"), note("2", "/n/ideas.md")
        self.nameless = note("3")

    def names(self):
        return [one.path.name if one.path else one.note for one in self.edited.entries]

    def test_the_latest_comes_first(self):
        added = [self.edited.add(one) for one in (self.plan, self.ideas, self.plan)]
        self.assertEqual(added, [True, True, False])
        self.assertEqual(self.names(), ["plan.md", "ideas.md"])

    def test_opened_again(self):
        self.edited.add(self.plan)
        self.assertFalse(self.edited.add(note("another id", "/n/plan.md")))

    def test_closed(self):
        self.edited.add(self.nameless)
        self.edited.add(self.plan)
        self.edited.forget(self.nameless)
        self.edited.forget(self.plan)
        self.assertEqual(self.names(), ["plan.md"])

    def test_moved(self):
        self.edited.add(self.nameless)
        self.edited.add(self.plan)
        self.edited.relocate(lambda path: path.with_name("moved.md"))
        self.assertEqual(self.names(), ["moved.md", "3"])

    def test_taken_off(self):
        self.edited.add(self.plan)
        self.edited.add(self.ideas)
        self.edited.remove(self.edited.entries[:1])
        self.assertEqual(self.names(), ["plan.md"])
        self.assertTrue(self.edited.add(self.ideas))

    def test_has_a_limit(self):
        for number in range(MOST + 5):
            self.edited.add(note(str(number)))
        self.assertEqual(len(self.edited.entries), MOST)
        self.assertEqual(self.names()[0], str(MOST + 4))


if __name__ == "__main__":
    unittest.main()
