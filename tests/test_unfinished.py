# SPDX-License-Identifier: GPL-3.0-or-later
"""Kills changes to files at every step, and tries what the next start makes of that. Run
it with python -m unittest tests/test_unfinished.py"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lull.file_changes import Changes, apply
from lull.unfinished import PLAN, Plan, recover

FILES = ("a.md", "b.md", "c.md", "work/plan.md", "work/deep/x.md")


class Killed(BaseException):
    """No code may catch this."""


class Unfinished(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lull-test-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.fill()

    def fill(self):
        for path in self.root.iterdir():
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        for name in FILES:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name)

    def files(self):
        return {
            str(path.relative_to(self.root)): path.read_text()
            for path in self.root.rglob("*")
            if path.is_file()
        }

    def changes(self, moves=(), copies=(), trash=(), new=()):
        def pairs(those):
            return [(self.root / one, self.root / two) for one, two in those]

        trash = [self.root / name for name in trash]
        new = [(self.root / name, False) for name in new]
        return Changes(pairs(moves), pairs(copies), trash, new, {})

    def crash(self, act, steps):
        """Do this, but stop for good after that many renames. Returns whether it got
        that far. The folder is out of reach from then on, so that nothing can clean up,
        as if the process were gone."""
        rename, done = Path.rename, 0
        away = self.root.with_name(f"{self.root.name}-away")

        def count(path, target):
            nonlocal done
            if done == steps:
                rename(self.root, away)
                raise Killed
            done += 1
            return rename(path, target)

        try:
            with patch.object(Path, "rename", count):
                act()
        except (Killed, OSError):
            if not away.exists():
                raise
        if not away.exists():
            return False
        self.assertFalse(self.root.exists())
        away.rename(self.root)
        return True

    def everywhere(self, changes):
        """Yields after a crash at each step."""
        steps = 0
        while self.crash(lambda: apply(self.root, changes, os.unlink), steps):
            yield steps
            self.fill()
            steps += 1
        self.fill()
        self.assertGreater(steps, 1)

    def assert_clean(self):
        self.assertEqual([*self.root.glob(".lull-*")], [])

    def test_everything_goes_back(self):
        swap = [("a.md", "b.md"), ("b.md", "a.md")]
        folders = [("work/deep", "deep"), ("work", "deep/work"), ("c.md", "work/c.md")]
        inside = [("work", "job"), ("work/plan.md", "job/first.md")]
        before = self.files()
        for moves in (swap, folders, inside):
            for steps in self.everywhere(self.changes(moves)):
                said = recover(self.root)
                self.assertEqual(self.files(), before)
                self.assertEqual(bool(said), steps > 0)
                self.assert_clean()
                self.assertEqual(recover(self.root), "")

    def test_a_crash_while_putting_back(self):
        moves = [("work", "job"), ("work/plan.md", "a.md"), ("a.md", "b.md")]
        moves.append(("b.md", "job/b.md"))
        before, changes = self.files(), self.changes(moves)
        for steps in range(9):
            for again in range(12):
                self.fill()
                self.crash(lambda: apply(self.root, changes, os.unlink), steps)
                if steps == 8:
                    continue  # it was done
                self.crash(lambda: recover(self.root), again)
                recover(self.root)
                with self.subTest(steps=steps, again=again):
                    self.assertEqual(self.files(), before)
                    self.assert_clean()

    def test_trash(self):
        """What is in the trash stays there, and nothing else is lost."""
        changes = self.changes([("b.md", "a.md")], trash=["a.md", "c.md"])
        before = self.files()
        for _ in self.everywhere(changes):
            recover(self.root)
            after = self.files()
            gone = before.keys() - after.keys()
            self.assertLessEqual(gone, {"a.md", "c.md"})
            self.assertEqual(after, {k: v for k, v in before.items() if k not in gone})
            self.assert_clean()

    def test_copies_and_new_files(self):
        """Some may be there already. They never take the place of what was there."""
        changes = self.changes(
            [("a.md", "z.md")], copies=[("b.md", "a.md"), ("work", "w")], new=["n.md"]
        )
        for _ in self.everywhere(changes):
            recover(self.root)
            after = self.files()
            self.assertIn("a.md", (after["a.md"], after.get("a-1.md")))
            for name in FILES[1:]:
                self.assertEqual(after[name], name)
            self.assert_clean()

    def test_a_name_that_is_taken_by_now(self):
        changes = self.changes([("a.md", "z.md")])
        self.assertTrue(self.crash(lambda: apply(self.root, changes, None), 1))
        (self.root / "a.md").write_text("newer")
        recover(self.root)
        self.assertEqual(self.files()["a.md"], "newer")
        self.assertEqual(self.files()["a-1.md"], "a.md")

    def test_not_while_another_window_is_busy(self):
        waiting = self.root / ".lull-busy"
        waiting.mkdir()
        plan = Plan(waiting)
        plan.write(self.root, [(self.root / "a.md", self.root / "z.md")])
        (self.root / "a.md").rename(waiting / "0")
        self.assertEqual(recover(self.root), "")
        self.assertTrue((waiting / "0").exists())
        plan.close()
        self.assertTrue((waiting / PLAN).exists())  # because something still waits
        self.assertIn("went back", recover(self.root))
        self.assertTrue((self.root / "a.md").exists())
        self.assert_clean()

    def test_leftovers_without_a_plan(self):
        waiting = self.root / ".lull-old"
        waiting.mkdir()
        (waiting / "0").write_text("text")
        self.assertIn(".lull-old", recover(self.root))
        self.assertEqual((waiting / "0").read_text(), "text")


if __name__ == "__main__":
    unittest.main()
