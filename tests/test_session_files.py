# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries how sessions are kept, in a temporary folder. Run it with
python -m unittest tests/test_session_files.py"""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from lull.session_files import (
    Broken,
    InUse,
    SessionFiles,
    Stored,
    StoredFiles,
    StoredNote,
    StoredPanel,
    StoredSearch,
    StoredTyped,
    known_vaults,
)

NAMED = "11111111-1111-4111-8111-111111111111"
NAMELESS = "22222222-2222-4222-8222-222222222222"
SETTINGS = {"line_length": 100, "hide_marks": True}


class Sessions(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lull-test-"))
        self.addCleanup(shutil.rmtree, self.root)
        self.vault = self.root / "notes"
        self.notes = [
            StoredNote(NAMELESS, None, 3, "live", None, True),
            StoredNote(NAMED, self.vault / "ä b.md", 0, "source", "abc", False),
        ]
        files = StoredFiles([self.vault / "work"], self.vault / "work" / "ö.md")
        search = StoredSearch("cat|dog", None, self.vault / "ö.md", 12)
        self.panel = StoredPanel(True, "Files", files, search)
        self.typed = StoredTyped(["w", "e çay"], ["cat|dog"])

    def open(self, vault=None):
        files = SessionFiles(vault or self.vault, self.root / "state")
        self.addCleanup(files.close)
        return files

    def store_and_reopen(self):
        files = self.open()
        files.store(
            Stored(self.notes, SETTINGS, self.panel, self.typed),
            {NAMELESS: "häl\r\nlo\n"},
        )
        files.close()
        return self.open()

    def test_nothing_yet(self):
        self.assertIsNone(self.open().load())

    def test_comes_back_as_it_was(self):
        files = self.store_and_reopen()
        self.assertEqual(
            files.load(), Stored(self.notes, SETTINGS, self.panel, self.typed)
        )
        self.assertEqual(files.text(NAMELESS), "häl\r\nlo\n")

    def test_panel_that_never_opened(self):
        self.panel = StoredPanel(False, "Open", None)
        self.assertEqual(self.store_and_reopen().load().panel, self.panel)

    def test_panel_from_before_searches_were_kept(self):
        files = self.store_and_reopen()
        found = json.loads((files.place / "session.json").read_text())
        del found["panel"]["search"]
        (files.place / "session.json").write_text(json.dumps(found))
        self.assertEqual(files.load().panel, self.panel._replace(search=None))

    def test_session_from_before_the_panel_was_kept(self):
        files = self.store_and_reopen()
        found = json.loads((files.place / "session.json").read_text())
        del found["panel"]
        del found["typed"]
        (files.place / "session.json").write_text(json.dumps(found))
        stored = files.load()
        self.assertEqual((stored.panel, stored.typed), (None, None))

    def test_only_one_window_has_it(self):
        self.open()
        with self.assertRaises(InUse):
            self.open()

    def test_folders_with_the_same_name_stay_apart(self):
        self.store_and_reopen()
        self.assertIsNone(self.open(self.root / "other" / "notes").load())

    def test_text_goes_once_it_is_saved(self):
        files = self.store_and_reopen()
        files.load()
        files.text(NAMELESS)
        files.store(Stored(self.notes[1:], SETTINGS, self.panel), {})
        self.assertEqual(list(files.place.glob("*.md")), [])

    def test_broken_session_is_put_aside_with_its_texts(self):
        files = self.store_and_reopen()
        (files.place / "session.json").write_text("{ oops")
        with self.assertRaises(Broken) as caught:
            files.load()
        self.assertEqual(Path(str(caught.exception)).read_text(), "{ oops")
        files.store(Stored([], SETTINGS, None), {})
        self.assertEqual(len(list(files.place.glob("*.md"))), 1)

    def test_known_vaults(self):
        others = [self.root / name for name in ("first", "last", "gone")]
        for number, vault in enumerate([*others, self.vault]):
            files = self.open(vault)
            files.store(Stored([], SETTINGS, None), {})
            os.utime(files.place / "lock", (number, number))
            if vault.name != "gone":
                vault.mkdir()
        (self.root / "state" / "odd").mkdir()
        (self.root / "state" / "odd" / "session.json").write_text("[]")
        found = known_vaults(self.root / "state")
        self.assertEqual(found, [self.vault, others[1], others[0]])

    def test_no_vaults_yet(self):
        self.assertEqual(known_vaults(self.root / "state"), [])

    def test_id_can_not_lead_elsewhere(self):
        self.notes = [self.notes[0]._replace(id="../../secret")]
        files = self.open()
        files.store(Stored(self.notes, SETTINGS, self.panel, self.typed), {})
        with self.assertRaises(Broken):
            files.load()

    def test_only_for_its_owner(self):
        place = self.store_and_reopen().place
        self.assertEqual(place.stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
