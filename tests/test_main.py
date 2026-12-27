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

    def test_leaves_a_read_only_note_alone(self):
        window = SimpleNamespace(
            find_note=lambda _: None,
            _session=SimpleNamespace(has_unsaved=lambda _: False),
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "note.md")
            path.write_text("[x](old.md)")
            path.chmod(0o444)
            said = Window.correct_addresses(window, {path: {"old.md": "new.md"}})
            self.assertEqual(path.read_text(), "[x](old.md)")
        self.assertEqual(said, "links not corrected in note.md")


class QuitNote(unittest.TestCase):
    def quit(self, *notes, force=False):
        """With the first of these notes in sight. Returns what is closed, or said."""
        done = []
        window = SimpleNamespace(
            note=notes[0],
            open_notes=list(notes),
            quit=lambda: done.append("Lull"),
            say=done.append,
            new_note=lambda: self.note(blank=True),
            go_to_note=lambda _: None,
            _forget=lambda note: done.append(note),
            _panel=SimpleNamespace(refresh=lambda: None),
        )
        window.close_note = lambda **more: Window.close_note(window, **more)
        Window.quit_note(window, force=force)
        return done

    def note(self, path=None, modified=False, blank=False):
        return SimpleNamespace(path=path, modified=modified, blank=blank)

    def test_closes_the_note(self):
        note = self.note("a.md")
        self.assertEqual(self.quit(note), [note])
        self.assertEqual(self.quit(note, self.note("b.md")), [note])

    def test_asks_about_unsaved_changes(self):
        for path, save in (("a.md", ":wq"), (None, ":wq name")):
            note = self.note(path, modified=True)
            said = f"unsaved changes: {save} to save them, :q! to drop them"
            self.assertEqual(self.quit(note), [said])
            self.assertEqual(self.quit(note, force=True), [note])

    def test_an_empty_note(self):
        """Text that was typed and deleted again is not worth a question."""
        note = self.note(modified=True, blank=True)
        self.assertEqual(self.quit(note), ["Lull"])
        self.assertEqual(self.quit(note, self.note("b.md")), [note])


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
