# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries how pasted images are named. Run it with
python -m unittest tests/test_image_paste.py"""

import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import gi

gi.require_version("Gdk", "4.0")

from lull.image_paste import new_file

NOW = time.strptime("2026-12-24 15:04:05", "%Y-%m-%d %H:%M:%S")


class NewFile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_never_one_that_is_there(self):
        names = [new_file(self.root, NOW).name for _ in range(3)]
        start = "pasted-image-20261224150405"
        self.assertEqual(names, [f"{start}.png", f"{start}-2.png", f"{start}-3.png"])

    def test_two_at_once(self):
        with ThreadPoolExecutor(8) as pool:
            paths = list(pool.map(lambda _: new_file(self.root, NOW), range(40)))
        self.assertEqual(len(set(paths)), 40)

    def test_a_link_that_leads_nowhere(self):
        first = new_file(self.root, NOW)
        first.unlink()
        first.symlink_to(self.root / "gone")
        self.assertNotEqual(new_file(self.root, NOW), first)
        self.assertFalse((self.root / "gone").exists())


if __name__ == "__main__":
    unittest.main()
