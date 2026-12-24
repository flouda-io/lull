# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries that unsaved text follows a note that moves, with a window that only has what
that needs. Run it with python -m unittest tests/test_session.py"""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from lull.file_changes import Changes
from lull.profile import Profile
from lull.session import Session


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


if __name__ == "__main__":
    unittest.main()
