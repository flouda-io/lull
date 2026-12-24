# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries what a template puts in a note. Run it with
python -m unittest tests/test_templates.py"""

import tempfile
import unittest
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")

from lull.completions import complete
from lull.templates import template_names, template_text


class Templates(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def make(self, name, text=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_names(self):
        self.assertEqual(template_names(self.root), [])
        self.make("templates/version 1.2.md")
        self.make("templates/work/meeting.md")
        self.make("other.md")
        names = ["version 1.2", "work/meeting"]
        self.assertEqual(template_names(self.root), names)
        found = [one.text for one in complete("template ", self.root, list)]
        self.assertEqual(found, [f"template {name}" for name in names])
        found = [one.text for one in complete("template meet", self.root, list)]
        self.assertEqual(found, ["template work/meeting"])

    def test_text(self):
        self.make("templates/meeting.md", "# Meeting\n\n- {{date}}\n\n")
        for name in ("meeting", "meeting.md"):
            text = template_text(self.root, name, self.root / "new.md")
            self.assertEqual(text, "# Meeting\n\n- {{date}}")
        self.assertIsNone(template_text(self.root, "gone", self.root / "new.md"))

    def test_links_and_images(self):
        self.make("index.md")
        self.make("templates/logo.png")
        self.make("templates/a.md", "[i](../index.md#x) ![](logo.png) [g](gone.md)")
        self.assertEqual(
            template_text(self.root, "a", self.root / "work/new.md"),
            "[i](../index.md#x) ![](../templates/logo.png) [g](gone.md)",
        )
        self.assertEqual(
            template_text(self.root, "a", self.root / "new.md"),
            "[i](index.md#x) ![](templates/logo.png) [g](gone.md)",
        )


if __name__ == "__main__":
    unittest.main()
