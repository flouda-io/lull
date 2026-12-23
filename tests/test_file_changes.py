# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries what the explorer does to files, in a temporary folder. Run it with
python -m unittest tests/test_file_changes.py"""

import shutil
import tempfile
import unittest
from pathlib import Path

from lull.file_changes import Problem, apply, find_changes

FILES = ("a.md", "b.md", "work/index.md", "work/plan.md", "work/deep/x.md", "home/y.md")


class FileChanges(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lull-test-"))
        self.addCleanup(shutil.rmtree, self.root)
        for name in FILES:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)  # so that it shows where a file came from
        self.trashed = []
        self.refused = set()  # what the trash does not take

    def trash(self, path):
        name = str(path.relative_to(self.root))
        if name in self.refused:
            raise OSError("no trash here")
        self.trashed.append(name)
        shutil.rmtree(path) if path.is_dir() else path.unlink()

    def edit(self, *lines, closed=()):
        """Each line is (text, origin). Everything counts as shown, except what is in
        a closed folder."""
        hidden = [self.root / name for name in closed]
        shown = {
            path: path.is_dir()
            for path in self.root.rglob("*")
            if not any(folder in path.parents for folder in hidden)
        }
        texts = [text for text, _ in lines]
        origins = [origin and self.root / origin for _, origin in lines]
        changes = find_changes(self.root, texts, origins, shown)
        apply(self.root, changes, self.trash)
        return changes

    def files(self):
        return {
            str(path.relative_to(self.root)): path.read_text()
            for path in self.root.rglob("*")
            if path.is_file()
        }

    BOTH = (("a.md", "a.md"), ("b.md", "b.md"))
    HOME = (("home/", "home"),)
    WORK = (("work/", "work"),)
    CLOSED = ("home", "work")

    def test_nothing(self):
        before = self.files()
        changes = self.edit(*self.HOME, *self.WORK, *self.BOTH, closed=self.CLOSED)
        self.assertEqual(changes.size, 0)
        self.assertEqual(self.files(), before)

    def test_swap_names(self):
        lines = (("b.md", "a.md"), ("a.md", "b.md"))
        self.edit(*self.HOME, *self.WORK, *lines, closed=self.CLOSED)
        self.assertEqual(self.files()["a.md"], "b.md")
        self.assertEqual(self.files()["b.md"], "a.md")
        self.assertEqual(self.trashed, [])

    def test_rename_folder_and_a_note_in_it(self):
        self.edit(
            *self.HOME,
            ("jobs", "work"),
            ("    deep/", "work/deep"),
            ("    index.md", "work/index.md"),
            ("    goals", "work/plan.md"),
            *self.BOTH,
            closed=("home", "work/deep"),
        )
        files = self.files()
        self.assertEqual(files["jobs/goals.md"], "work/plan.md")
        self.assertEqual(files["jobs/index.md"], "work/index.md")
        self.assertEqual(files["jobs/deep/x.md"], "work/deep/x.md")
        self.assertEqual(len(files), len(FILES))
        self.assertEqual(self.trashed, [])

    def test_save_a_note_from_a_trashed_folder(self):
        lines = (*self.HOME, *self.BOTH, ("plan.md", "work/plan.md"))
        self.edit(*lines, closed=("home", "work/deep"))
        self.assertEqual(self.files()["plan.md"], "work/plan.md")
        self.assertEqual(self.trashed, ["work"])
        self.assertFalse((self.root / "work").exists())

    def test_move_into_renamed_folder(self):
        self.edit(
            ("house/", "home"),
            ("    y.md", "home/y.md"),
            ("    a.md", "a.md"),
            *self.WORK,
            ("b.md", "b.md"),
            closed=("work",),
        )
        self.assertEqual(self.files()["house/a.md"], "a.md")
        self.assertEqual(self.files()["house/y.md"], "home/y.md")

    def test_copy_note_and_folder(self):
        self.edit(
            *self.HOME,
            *self.WORK,
            ("work 2/", "work"),
            *self.BOTH,
            ("c.md", "a.md"),
            closed=self.CLOSED,
        )
        files = self.files()
        self.assertEqual(files["c.md"], files["a.md"])
        self.assertEqual(files["work 2/deep/x.md"], "work/deep/x.md")
        self.assertEqual(files["work/deep/x.md"], "work/deep/x.md")

    def test_new(self):
        lines = (("ideas", None), ("empty/", None), ("    c", None))
        self.edit(*self.HOME, *self.WORK, *self.BOTH, *lines, closed=self.CLOSED)
        self.assertEqual(self.files()["ideas.md"], "")
        self.assertEqual(self.files()["empty/c.md"], "")

    def test_never_replaces(self):
        before = self.files()
        same = (("a.md", "a.md"), ("a.md", "b.md"))
        with self.assertRaises(Problem):
            self.edit(*self.HOME, *self.WORK, *same, closed=self.CLOSED)
        # This one is in a closed folder, so the list doesn't show it.
        with self.assertRaises(Problem):
            self.edit(
                *self.HOME, *self.WORK, *self.BOTH, ("home/y", None), closed=self.CLOSED
            )
        self.assertEqual(self.files(), before)

    def test_bad_indentation(self):
        with self.assertRaises(Problem):
            self.edit(*self.BOTH, ("    c.md", None))

    def test_puts_everything_back(self):
        before = self.files()
        # In the end, y.md would land on the one that the closed folder has.
        with self.assertRaises(OSError):
            self.edit(
                ("house/", "home"),
                ("    y.md", "a.md"),
                *self.WORK,
                ("b2.md", "b.md"),
                ("new.md", None),
                closed=self.CLOSED,
            )
        self.assertEqual(self.files(), before)
        self.assertEqual([*self.root.glob(".lull-*")], [])

    def test_trashes_nothing_when_something_fails(self):
        before = self.files()
        # As above, and work goes to the trash.
        with self.assertRaises(OSError):
            self.edit(
                ("house/", "home"),
                ("    y.md", "a.md"),
                ("b.md", "b.md"),
                closed=("home",),
            )
        self.assertEqual(self.files(), before)
        self.assertEqual(self.trashed, [])
        self.assertEqual([*self.root.glob(".lull-*")], [])

    def test_puts_everything_back_without_a_trash(self):
        before = self.files()
        self.refused = {"a.md"}
        with self.assertRaises(OSError):
            self.edit(*self.HOME, *self.WORK, ("a.md", "b.md"), closed=self.CLOSED)
        self.assertEqual(self.files(), before)
        self.assertEqual([*self.root.glob(".lull-*")], [])

    def test_puts_a_moved_folder_back_without_a_trash(self):
        before = self.files()
        self.refused = {"work/deep/x.md"}
        lines = (*self.HOME, ("deep/", "work/deep"), *self.BOTH)
        with self.assertRaises(OSError):
            self.edit(*lines, closed=("home",))
        self.assertEqual(self.files(), before)
        self.assertEqual([*self.root.glob(".lull-*")], [])

    def test_says_what_is_in_the_trash_already(self):
        self.refused = {"b.md"}
        with self.assertRaisesRegex(OSError, "already in the trash: a.md"):
            self.edit(*self.HOME, *self.WORK, closed=self.CLOSED)
        self.assertEqual(self.files()["b.md"], "b.md")

    def test_trash_a_note_and_give_its_name_to_another(self):
        self.edit(*self.HOME, *self.WORK, ("a.md", "b.md"), closed=self.CLOSED)
        self.assertEqual(self.files()["a.md"], "b.md")
        self.assertNotIn("b.md", self.files())
        self.assertEqual(self.trashed, ["a.md"])

    def test_trash_from_a_folder_that_leaves_a_trashed_one(self):
        lines = (*self.HOME, ("deep/", "work/deep"), *self.BOTH)
        self.edit(*lines, closed=("home",))
        self.assertTrue((self.root / "deep").is_dir())
        self.assertNotIn("deep/x.md", self.files())
        self.assertFalse((self.root / "work").exists())
        self.assertEqual(self.trashed, ["work/deep/x.md", "work"])


if __name__ == "__main__":
    unittest.main()
