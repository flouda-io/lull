# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries what happens to images when a note gets its name. Run it with
python -m unittest tests/test_image_moves.py"""

import tempfile
import unittest
from pathlib import Path

from lull.file_changes import Changes, apply, find_changes
from lull.image_moves import ImageMoves, correct, follow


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
        path.parent.mkdir(parents=True, exist_ok=True)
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


class Follow(unittest.TestCase):
    """Moves and copies notes as the Files tab does."""

    make = Moves.make
    there = Moves.there

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.make("work/attachments/a.png")
        self.make("images/b.png")
        self.make("home/x.md", "")
        self.make("work/plan.md", "![](attachments/a.png) ![](../images/b.png)")

    def edit(self, *lines, open_texts=None):
        """Each line is its text and origin. What is not in them must not be shown."""
        paths = [origin and self.root / origin for _, origin in lines]
        shown = {path: path.is_dir() for path in paths if path}
        changes = find_changes(self.root, [text for text, _ in lines], paths, shown)
        texts = {self.root / name: text for name, text in (open_texts or {}).items()}
        images = follow(self.root, changes, texts)

        def trash(path):
            raise AssertionError(f"nothing goes to the trash, but {path} did")

        apply(self.root, changes.along(images.moves), trash)
        for path, addresses in images.fixes.items():
            path.write_text(correct(path.read_text(), addresses))
        return images

    def text(self, name):
        return (self.root / name).read_text()

    HOME = ("home/", "home")
    WORK = ("work/", "work")

    def test_to_another_folder(self):
        self.edit(self.HOME, self.WORK, ("plan.md", "work/plan.md"))
        self.assertEqual(
            self.text("plan.md"), "![](attachments/a.png) ![](images/b.png)"
        )
        self.assertTrue(self.there("attachments/a.png"))
        self.assertFalse(self.there("work/attachments/a.png"))

    def test_nothing_to_do_for_another_name(self):
        images = self.edit(self.WORK, ("    new.md", "work/plan.md"))
        self.assertEqual(images, ([], {}))

    def test_a_whole_folder(self):
        self.edit(self.HOME, ("    work/", "work"))
        text = "![](attachments/a.png) ![](../../images/b.png)"
        self.assertEqual(self.text("home/work/plan.md"), text)
        self.assertTrue(self.there("home/work/attachments/a.png"))

    def test_a_copy_leaves_the_image(self):
        lines = (
            self.WORK,
            ("    plan.md", "work/plan.md"),
            ("plan.md", "work/plan.md"),
        )
        self.edit(self.HOME, *lines)
        text = "![](work/attachments/a.png) ![](images/b.png)"
        self.assertEqual(self.text("plan.md"), text)
        self.assertTrue(self.there("work/attachments/a.png"))

    def test_one_that_another_note_shows_stays(self):
        self.make("work/other.md", "![](attachments/a.png)")
        self.edit(self.HOME, self.WORK, ("plan.md", "work/plan.md"))
        text = "![](work/attachments/a.png) ![](images/b.png)"
        self.assertEqual(self.text("plan.md"), text)

    def test_out_of_a_folder_that_goes_to_the_trash(self):
        changes = Changes(
            [(self.root / "work/plan.md", self.root / "plan.md")],
            [],
            [self.root / "work"],
            [],
            {},
        )
        image = "attachments/a.png"
        moves, _ = follow(self.root, changes, {})
        self.assertEqual(moves, [(self.root / "work" / image, self.root / image)])

    def test_move_and_copy_at_once(self):
        lines = (("plan.md", "work/plan.md"), ("copy.md", "work/plan.md"))
        self.edit(self.HOME, self.WORK, *lines)
        text = "![](attachments/a.png) ![](images/b.png)"
        self.assertEqual(self.text("plan.md"), text)
        self.assertEqual(self.text("copy.md"), text)

    def test_one_that_is_not_saved_yet(self):
        self.make("work/attachments/new.png")
        texts = {"work/plan.md": "![](attachments/new.png)"}
        self.edit(self.HOME, self.WORK, ("plan.md", "work/plan.md"), open_texts=texts)
        self.assertTrue(self.there("attachments/new.png"))


if __name__ == "__main__":
    unittest.main()
