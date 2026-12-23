# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries what happens to images when a note gets its name. Run it with
python -m unittest tests/test_image_moves.py"""

import tempfile
import unittest
from pathlib import Path

from lull.image_moves import ImageMoves


class Moves(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.work = self.root / "work"
        self.make("attachments/a.png")
        self.make("images/b c.png")
        self.work.mkdir()

    def make(self, name, content="image"):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(content)

    def move(self, text, folder=None, others=()):
        moves = ImageMoves(text, self.root, folder or self.work, others)
        moves.copy()
        self.assertEqual(moves.finish(), "")
        return moves.text

    def there(self, name):
        return (self.root / name).exists()

    def test_a_pasted_one_moves_along(self):
        text = "é ![](attachments/a.png) and ![](attachments/a.png)"
        self.assertEqual(self.move(text), text)
        self.assertTrue(self.there("work/attachments/a.png"))
        self.assertFalse(self.there("attachments/a.png"))

    def test_nothing_changes_in_the_root(self):
        text = "![](attachments/a.png)"
        self.assertEqual(self.move(text, self.root), text)
        self.assertTrue(self.there("attachments/a.png"))

    def test_others_stay_and_get_the_right_path(self):
        self.assertEqual(
            self.move("é\n![x](<images/b c.png>) ![](attachments/a.png)"),
            "é\n![x](../images/b%20c.png) ![](attachments/a.png)",
        )
        self.assertTrue(self.there("images/b c.png"))

    def test_one_that_another_note_shows_stays(self):
        self.make("other.md", "![](attachments/a.png)")
        text = self.move("![](attachments/a.png)")
        self.assertEqual(text, "![](../attachments/a.png)")
        self.assertTrue(self.there("attachments/a.png"))

    def test_one_that_an_open_note_shows_stays(self):
        self.move("![](attachments/a.png)", others=["![](attachments/a.png)"])
        self.assertTrue(self.there("attachments/a.png"))

    def test_never_over_another_file(self):
        (self.work / "attachments").mkdir()
        (self.work / "attachments/a.png").write_text("another")
        text = self.move("![](attachments/a.png)")
        self.assertEqual(text, "![](../attachments/a.png)")
        self.assertEqual((self.work / "attachments/a.png").read_text(), "another")

    def test_no_file_and_code(self):
        text = "![](gone.png) ![](https://a.net/a.png)\n\n`![](attachments/a.png)`"
        self.assertEqual(self.move(text), text)
        self.assertTrue(self.there("attachments/a.png"))

    def test_undo(self):
        moves = ImageMoves("![](attachments/a.png)", self.root, self.work, [])
        moves.copy()
        moves.undo()
        self.assertTrue(self.there("attachments/a.png"))
        self.assertFalse(self.there("work/attachments/a.png"))


if __name__ == "__main__":
    unittest.main()
