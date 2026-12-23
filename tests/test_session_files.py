# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries how sessions are kept, in a temporary folder. Run it with
python -m unittest tests/test_session_files.py"""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from lull.edited import Edited
from lull.session_files import (
    Broken,
    InUse,
    NoteFiles,
    Stored,
    StoredFiles,
    StoredNote,
    StoredPanel,
    StoredSearch,
    StoredTyped,
    Unsaved,
    VaultFiles,
)
from lull.version_tree import Aside

NAMED = "11111111-1111-4111-8111-111111111111"
NAMELESS = "22222222-2222-4222-8222-222222222222"
SETTINGS = {"line_length": 100, "hide_marks": True}


class Sessions(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lull-test-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.vault = self.root / "notes"
        self.notes = [
            StoredNote(NAMELESS, None, 3, "live"),
            StoredNote(NAMED, self.vault / "ä b.md", 0, "source"),
        ]
        files = StoredFiles([self.vault / "work"], self.vault / "work" / "ö.md")
        search = StoredSearch("cat|dog", None, self.vault / "ö.md", 12)
        self.panel = StoredPanel(True, "Files", files, search)
        self.typed = StoredTyped(["w", "e çay"], ["cat|dog"])
        self.edited = [Edited(NAMELESS, None), Edited(None, self.vault / "ö.md")]

    def open(self, vault=None):
        files = VaultFiles(self.root / "state", vault or self.vault)
        self.addCleanup(files.close)
        return files

    def store_and_reopen(self):
        files = self.open()
        files.store(
            Stored(self.notes, SETTINGS, self.panel, self.typed, self.edited),
            {NAMELESS: "häl\r\nlo\n"},
        )
        files.close()
        return self.open()

    def test_nothing_yet(self):
        self.assertIsNone(self.open().load())

    def test_comes_back_as_it_was(self):
        files = self.store_and_reopen()
        self.assertEqual(
            files.load(),
            Stored(self.notes, SETTINGS, self.panel, self.typed, self.edited),
        )
        self.assertEqual(files.text(NAMELESS), "häl\r\nlo\n")

    def test_panel_that_never_opened(self):
        self.panel = StoredPanel(False, "Open", None)
        self.assertEqual(self.store_and_reopen().load().panel, self.panel)

    def test_panel_from_before_searches_were_kept(self):
        files = self.store_and_reopen()
        found = json.loads((files.place / "vault.json").read_text())
        del found["panel"]["search"]
        (files.place / "vault.json").write_text(json.dumps(found))
        self.assertEqual(files.load().panel, self.panel._replace(search=None))

    def test_session_from_before_the_panel_was_kept(self):
        files = self.store_and_reopen()
        found = json.loads((files.place / "vault.json").read_text())
        del found["panel"]
        del found["typed"]
        del found["edited"]
        (files.place / "vault.json").write_text(json.dumps(found))
        stored = files.load()
        self.assertEqual((stored.panel, stored.typed, stored.edited), (None, None, []))

    def test_only_one_window_has_it(self):
        self.open()
        with self.assertRaises(InUse):
            self.open()

    def test_moved_vault(self):
        self.store_and_reopen().close()
        moved = self.root / "moved"
        stored = self.open(moved).load()
        self.assertEqual(stored.notes[1].path, moved / "ä b.md")
        self.assertEqual(stored.panel.files.place, moved / "work" / "ö.md")

    def test_note_from_outside(self):
        outside = Path("/elsewhere/note.md")
        self.notes = [self.notes[1]._replace(path=outside)]
        self.assertEqual(self.store_and_reopen().load().notes[0].path, outside)

    def test_text_goes_once_it_is_saved(self):
        files = self.store_and_reopen()
        files.load()
        files.text(NAMELESS)
        files.store(Stored(self.notes[1:], SETTINGS, self.panel), {})
        self.assertEqual(list(files.place.glob("unnamed/*.md")), [])

    def test_broken_session_is_put_aside_with_its_texts(self):
        files = self.store_and_reopen()
        (files.place / "vault.json").write_text("{ oops")
        with self.assertRaises(Broken) as caught:
            files.load()
        self.assertEqual(Path(str(caught.exception)).read_text(), "{ oops")
        files.store(Stored([], SETTINGS, None), {})
        self.assertEqual(len(list(files.place.glob("unnamed/*.md"))), 1)

    def test_id_can_not_lead_elsewhere(self):
        self.notes = [self.notes[0]._replace(id="../../secret")]
        files = self.open()
        files.store(
            Stored(self.notes, SETTINGS, self.panel, self.typed, self.edited), {}
        )
        with self.assertRaises(Broken):
            files.load()


class UnsavedTexts(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lull-test-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.place = self.root / "plan.md"

    def open(self):
        files = NoteFiles(self.place)
        self.addCleanup(files.close)
        return files

    def test_comes_back(self):
        self.assertFalse(NoteFiles.has_text(self.place))
        files = self.open()
        self.assertIsNone(files.load())
        files.store(Unsaved("häl\r\nlo", "abc"))
        files.store(Unsaved("", "abc"))
        files.store(Unsaved("häl\r\nlo\n", "def"))
        files.close()
        self.assertTrue(NoteFiles.has_text(self.place))
        self.assertEqual(self.open().load()[:2], ("häl\r\nlo\n", "def"))

    def test_only_one_window_has_it(self):
        self.open()
        with self.assertRaises(InUse):
            self.open()

    def test_clear(self):
        files = self.open()
        files.store(Unsaved("text", None))
        files.clear()
        self.assertFalse(NoteFiles.has_text(self.place))
        files.store(Unsaved("text", None))  # the same text again
        self.assertEqual(files.load()[:2], ("text", None))

    def test_put_aside(self):
        files = self.open()
        files.store(Unsaved("theirs", "abc"))
        aside = files.put_aside()
        files.store(Unsaved("mine", "abc"))
        self.assertEqual((aside.read_text(), files.load()[0]), ("theirs", "mine"))

    def test_text_from_other_versions(self):
        unsaved = Unsaved("two", "abc", 2, [Aside("mine", 3), Aside("ö", None)])
        files = self.open()
        files.store(unsaved)
        files.close()
        self.assertEqual(self.open().load(), unsaved)

    def test_broken_details(self):
        files = self.open()
        files.store(Unsaved("text", "abc"))
        (self.place / "unsaved.json").write_text("[1")
        self.assertEqual(files.load()[:2], ("text", None))


if __name__ == "__main__":
    unittest.main()
