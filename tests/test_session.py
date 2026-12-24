# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries what happens to unsaved text and history when notes move or go to the trash, with
a window that only has what that needs. Run it with python -m unittest tests/test_session.py"""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from lull.file_changes import Changes
from lull.profile import Profile
from lull.session import Session
from lull.versions import Versions


class FollowsMoves(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.old, self.new = root / "old.md", root / "new.md"
        self.profile = Profile("default", root / "state")
        self.note = SimpleNamespace(
            id="1",
            path=self.old,
            text="unsaved",
            modified=True,
            blank=False,
            on_disk=None,
            base=None,
            asides=[],
            cursor_offset=0,
            preview=SimpleNamespace(mode="live"),
        )
        self.said = []
        window = SimpleNamespace(open_notes=[self.note], say=self.said.append)
        self.session = Session(window, self.profile)
        self.addCleanup(self.session.let_go)
        self.session._store()

    def kept(self, path):
        file = self.profile.note(path) / "unsaved.md"
        return file.read_text() if file.exists() else None

    def move(self):
        """As the window does it. Returns what went wrong."""
        problem = self.session.files_moved(
            Changes([(self.old, self.new)], [], [], [], {})
        )
        self.note.path = self.new
        self.assertEqual(self.session.finish(), [])
        return problem

    def test_a_move(self):
        self.assertEqual(self.move(), "")
        self.assertEqual((self.kept(self.old), self.kept(self.new)), (None, "unsaved"))

    def test_a_move_that_fails(self):
        """The open note still goes on under its new name, with its text."""
        with patch.object(self.profile, "move", side_effect=OSError(5, "broken")):
            self.assertIn("broken", self.move())
        self.assertEqual(self.kept(self.new), "unsaved")
        self.assertEqual(self.said, [])


class Trash(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.profile = Profile("default", self.root / "state")
        self.session = Session(SimpleNamespace(), self.profile)

    def write(self, *names):
        for name in names:
            Versions(self.profile.note(self.root / name)).record(name.encode())

    def move(self, moves, trash):
        moves = [(self.root / old, self.root / new) for old, new in moves]
        trash = [self.root / name for name in trash]
        problem = self.session.files_moved(Changes(moves, [], trash, [], {}))
        self.assertEqual(problem, "")

    def history(self, name):
        """The text of each version."""
        versions = Versions(self.profile.note(self.root / name))
        return [versions.text(one) for one in versions.load().versions]

    def test_a_note(self):
        self.write("a.md", "b.md")
        unsaved = self.profile.note(self.root / "a.md") / "unsaved.md"
        unsaved.write_text("unsaved")
        self.move([], ["a.md"])
        self.assertEqual((self.history("a.md"), self.history("b.md")), ([], ["b.md"]))
        self.assertEqual(unsaved.read_text(), "unsaved")

    def test_another_note_gets_its_name(self):
        self.write("a.md", "b.md")
        self.move([("b.md", "a.md")], ["a.md"])
        self.assertEqual(self.history("a.md"), ["b.md"])

    def test_a_folder_and_a_note_that_leaves_it(self):
        self.write("work/a.md", "work/deep/b.md", "work/leaves.md", "work-2/c.md")
        self.move([("work/leaves.md", "leaves.md")], ["work"])
        self.assertEqual(self.history("work/a.md"), [])
        self.assertEqual(self.history("work/deep/b.md"), [])
        self.assertEqual(self.history("leaves.md"), ["work/leaves.md"])
        self.assertEqual(self.history("work-2/c.md"), ["work-2/c.md"])


if __name__ == "__main__":
    unittest.main()
