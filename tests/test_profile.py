# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries where things are kept, and that they follow moved files, in a temporary folder.
Run it with python -m unittest tests/test_profile.py"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lull.profile import Profile, usable_name


class Profiles(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lull-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.root)
        self.notes = self.root / "notes"
        self.notes.mkdir()
        self.profile = Profile("default", self.root / "state")

    def know(self, path, text):
        """Keep something about a note."""
        place = self.profile.note(path)
        place.mkdir(parents=True)
        (place / "unsaved.md").write_text(text)

    def known(self, path):
        file = self.profile.note(path) / "unsaved.md"
        return file.read_text() if file.exists() else None

    def everything(self):
        """All that is kept, with the text of the files."""
        return {
            path: path.read_text() if path.is_file() else None
            for path in (self.root / "state").rglob("*")
        }

    def open_vault(self, folder, when):
        folder.mkdir(exist_ok=True)
        place = self.profile.vault(folder)
        place.mkdir(parents=True)
        for name in ("vault.json", "lock"):
            (place / name).touch()
        os.utime(place / "lock", (when, when))

    def test_a_vault_in_a_vault(self):
        work = self.notes / "work"
        self.open_vault(work, 1)
        self.assertEqual(self.profile.vaults(), [work])
        self.open_vault(self.notes, 2)  # the outer one can come later
        self.assertEqual(self.profile.vaults(), [self.notes, work])
        self.assertIn(
            self.profile.vault(self.notes).parent, self.profile.vault(work).parents
        )

    def test_the_last_vault(self):
        self.assertIsNone(self.profile.last_vault())
        one, two = self.notes / "one", self.notes / "two"
        self.open_vault(one, 1)
        self.open_vault(two, 2)
        self.assertEqual(self.profile.last_vault(), two)
        two.rmdir()
        self.assertIsNone(self.profile.last_vault())  # and not one
        self.assertEqual(self.profile.vaults(), [one])

    def test_the_vault_around_a_folder(self):
        around = self.profile.vault_around
        deep = self.notes / "work" / "deep"
        deep.mkdir(parents=True)
        self.assertEqual(around(deep), deep)
        self.open_vault(self.notes / "work", 3)
        self.assertEqual(around(deep), self.notes / "work")
        self.open_vault(self.notes, 1)
        self.assertEqual(around(deep), self.notes)
        self.assertEqual(around(self.notes), self.notes)
        self.assertEqual(around(self.root / "notes-2"), self.root / "notes-2")
        with patch.object(Path, "home", return_value=self.notes):
            self.assertEqual(around(deep), self.notes / "work")

    def test_folders_that_are_no_vault(self):
        self.know(self.notes / "plan.md", "text")
        self.open_vault(self.root / "gone", 1)
        (self.root / "gone").rmdir()
        self.assertEqual(self.profile.vaults(), [])

    def test_profiles_stay_apart(self):
        self.know(self.notes / "plan.md", "text")
        other = Profile("other", self.root / "state")
        self.assertTrue(other.is_new)
        self.assertFalse(other.note(self.notes / "plan.md").exists())
        self.assertFalse(Profile("other", self.root / "state").is_new)

    def test_names(self):
        for name in ("work", "my-notes_2", "iş"):
            self.assertTrue(usable_name(name), name)
        for name in ("", ".", "..", "a/b", "../x", ".hidden", "a\n"):
            self.assertFalse(usable_name(name), name)

    def test_only_for_its_owner(self):
        self.assertEqual((self.root / "state").stat().st_mode & 0o777, 0o700)

    # --- moving

    def test_renamed_note(self):
        old, new = self.notes / "a.md", self.notes / "work" / "b.md"
        self.know(old, "text")
        self.profile.move([(old, new)])
        self.assertEqual((self.known(old), self.known(new)), (None, "text"))

    def test_swapped_notes(self):
        one, two = self.notes / "1.md", self.notes / "2.md"
        self.know(one, "one")
        self.know(two, "two")
        self.profile.move([(one, two), (two, one)])
        self.assertEqual((self.known(one), self.known(two)), ("two", "one"))

    def test_folder_with_a_vault_and_a_note_that_leaves_it(self):
        old, new = self.notes / "old", self.notes / "new"
        self.open_vault(old, 1)
        self.know(old / "stays.md", "stays")
        self.know(old / "leaves.md", "leaves")
        old.rename(new)
        self.profile.move([(old / "leaves.md", self.notes / "leaves.md"), (old, new)])
        self.assertEqual(self.known(new / "stays.md"), "stays")
        self.assertEqual(self.known(self.notes / "leaves.md"), "leaves")
        self.assertEqual(self.profile.vaults(), [new])

    def test_a_move_that_fails_is_taken_back(self):
        one, two, three = (self.notes / f"{number}.md" for number in (1, 2, 3))
        for path, text in ((one, "one"), (two, "two"), (three, "three")):
            self.know(path, text)
        blocked = self.notes / "blocked" / "3.md"
        self.profile.vault(blocked.parent).parent.write_text("in the way")
        before = self.everything()
        with self.assertRaises(OSError):
            self.profile.move([(one, two), (two, one), (three, blocked)])
        self.assertEqual(self.everything(), before)

    def test_taken_back_into_a_folder_whose_name_was_used_again(self):
        old, new = self.notes / "work", self.notes / "archive"
        note, blocked = self.notes / "a.md", self.notes / "blocked" / "deep" / "b.md"
        self.know(old / "plan.md", "plan")
        self.know(note, "a")
        self.know(self.notes / "b.md", "b")
        new.mkdir()  # the files are there already
        self.profile.vault(self.notes / "blocked").parent.write_text("in the way")
        before = self.everything()
        moves = [(old, new), (note, old / "a.md"), (self.notes / "b.md", blocked)]
        with self.assertRaises(OSError):
            self.profile.move(moves)
        self.assertEqual(self.everything(), before)

    def test_nothing_from_a_deleted_note_sticks_to_another(self):
        gone, other = self.notes / "gone.md", self.notes / "other.md"
        self.know(gone, "of the deleted one")
        self.profile.move([(other, gone)])
        self.assertIsNone(self.known(gone))
        kept = list(self.profile.note(gone).parent.glob("*/unsaved.md"))
        self.assertEqual([one.read_text() for one in kept], ["of the deleted one"])


if __name__ == "__main__":
    unittest.main()
