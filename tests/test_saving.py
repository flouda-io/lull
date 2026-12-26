# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries what saving a note keeps, and when it refuses. Run it with
python -m unittest tests/test_saving.py"""

import tempfile
import unittest
from pathlib import Path

from lull.files import fingerprint
from lull.saving import NotSaved, save
from lull.undo import find_newer
from lull.version_tree import Aside
from lull.versions import Versions


class Saving(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "note.md"
        self.versions = Versions(self.root / "state")

    def save(self, text, known=None, **more):
        """known is the text that the file should have."""
        known = known if known is None else fingerprint(known.encode())
        return save(self.path, text.encode(), self.versions, known, **more)

    def history(self):
        """The text of each version, with that of its parent, and the current one."""
        tree = self.versions.load()
        texts = {one.number: self.versions.text(one) for one in tree.versions}
        found = [(texts[one.number], texts.get(one.parent)) for one in tree.versions]
        return found, texts[tree.current]

    def test_versions(self):
        self.assertEqual(self.save("one"), ("", []))
        self.save("two", "one")
        self.assertEqual(self.path.read_text(), "two")
        self.assertEqual(self.history(), ([("one", None), ("two", "one")], "two"))

    def test_read_only(self):
        self.save("one")
        self.path.chmod(0o444)
        with self.assertRaisesRegex(NotSaved, "read-only"):
            self.save("two", "one")
        self.assertEqual(self.path.read_text(), "one")
        self.save("two", "one", force=True)
        self.assertEqual(self.path.read_text(), "two")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o444)

    def test_text_that_was_set_aside(self):
        """Going back to an earlier version, and writing that or something else."""
        for text in ("one", "three"):
            with self.subTest(text):
                self.setUp()
                self.save("one")
                self.save("two", "one")
                asides = [Aside("later", 2), Aside("earlier", 1)]
                saved = self.save(text, "two", base=1, asides=asides)
                self.assertEqual(saved, ("", []))
                self.assertEqual(self.path.read_text(), text)
                found, current = self.history()
                self.assertIn(("later", "two"), found)
                self.assertIn(("earlier", "one"), found)
                self.assertEqual(current, text)
        self.assertEqual(found[-1], ("three", "one"))
        # Ctrl+R still goes to what was saved, not to what was set aside.
        tree = self.versions.load()
        self.assertEqual(find_newer(tree, 1, []), tree.versions[-1])

    def test_set_aside_and_nothing_to_write(self):
        self.save("one")
        self.save("one", "one", asides=[Aside("aside", 1)])
        self.assertEqual(self.history(), ([("one", None), ("aside", "one")], "one"))

    def test_set_aside_after_the_history_was_cleared(self):
        self.path.write_text("one")
        self.save("one", "one", asides=[Aside("aside", None)])
        self.assertEqual(self.history(), ([("one", None), ("aside", "one")], "one"))

    def test_set_aside_without_a_history_to_keep_it(self):
        (self.root / "state").write_text("in the way")
        asides = [Aside("later", 2), Aside("earlier", 1)]
        problem, left = self.save("one", asides=asides)
        self.assertEqual(self.path.read_text(), "one")
        self.assertIn("not in its history", problem)
        self.assertEqual(left, asides)

    def test_changed_by_someone_else(self):
        self.path.write_text("theirs")
        for known in (None, "mine"):
            with self.assertRaises(NotSaved):
                self.save("new", known, asides=[Aside("aside", None)])
        self.assertEqual(self.path.read_text(), "theirs")
        self.assertEqual(self.versions.load().versions, [])
        self.save("new", "mine", force=True)
        self.assertEqual(self.history(), ([("theirs", None), ("new", "theirs")], "new"))

    def test_no_such_folder(self):
        self.path = self.root / "gone/note.md"
        with self.assertRaises(NotSaved):
            self.save("text")


if __name__ == "__main__":
    unittest.main()
