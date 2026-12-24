# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries what the window says when something goes wrong, without opening one. Run it with
python -m unittest tests/test_main.py"""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from lull.main import GLib, Gtk, Window


class CorrectAddresses(unittest.TestCase):
    def correct(self, problem):
        window = SimpleNamespace(
            find_note=lambda _: None,
            keep_version=lambda *_, **__: problem,
            _session=SimpleNamespace(has_unsaved=lambda _: False),
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "note.md")
            path.write_text("[x](old.md)")
            fixes = {path: {"old.md": "new.md"}, Path(folder, "gone.md"): {}}
            said = Window.correct_addresses(window, fixes)
            self.assertEqual(path.read_text(), "[x](new.md)")
        return said

    def test_says_what_the_history_could_not_take(self):
        missed = "links not corrected in gone.md"
        self.assertEqual(self.correct(""), missed)
        self.assertEqual(self.correct("disk full"), f"note.md: disk full; {missed}")


class OpenOnTheWeb(unittest.TestCase):
    def launch(self, code):
        def finish(_):
            raise GLib.Error.new_literal(Gtk.DialogError.quark(), "no app", code)

        said = []
        launcher = SimpleNamespace(launch_finish=finish, get_uri=lambda: "https://a.b")
        Window._on_launched(SimpleNamespace(say=said.append), launcher, None)
        return said

    def test_says_when_it_fails(self):
        said = self.launch(Gtk.DialogError.FAILED)
        self.assertEqual(said, ["can't open https://a.b: no app"])

    def test_is_quiet_when_you_close_the_question(self):
        self.assertEqual(self.launch(Gtk.DialogError.DISMISSED), [])


if __name__ == "__main__":
    unittest.main()
