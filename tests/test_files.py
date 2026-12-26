# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries how files are written, in a temporary folder. Run it with
python -m unittest tests/test_files.py"""

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lull.files import as_text, write


class Text(unittest.TestCase):
    def test_text(self):
        self.assertEqual(as_text("iş\n".encode()), "iş\n")
        self.assertEqual(as_text(b""), "")

    def test_no_text(self):
        for data in (b"before\0after", b"\0", b"\xff"):
            with self.subTest(data), self.assertRaises(UnicodeDecodeError):
                as_text(data)


class Write(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "note.md"

    def names(self):
        return sorted(path.name for path in self.root.iterdir())

    def test_new_and_again(self):
        write(self.path, b"one")
        write(self.path, b"two")
        self.assertEqual(self.path.read_bytes(), b"two")
        self.assertEqual(self.names(), ["note.md"])

    def test_permissions_stay(self):
        self.path.touch()
        for mode in (0o600, 0o664):
            self.path.chmod(mode)
            write(self.path, b"text")
            self.assertEqual(self.path.stat().st_mode & 0o777, mode)

    def test_a_link_stays_a_link(self):
        write(self.path, b"one")
        link = self.root / "link.md"
        link.symlink_to(self.path)
        write(link, b"two")
        self.assertTrue(link.is_symlink())
        self.assertEqual(self.path.read_bytes(), b"two")

    def test_the_longest_name(self):
        path = self.root / f"{'n' * 252}.md"
        write(path, b"text")
        self.assertEqual(path.read_bytes(), b"text")

    def test_many_at_once(self):
        texts = [str(number).encode() * 100_000 for number in range(8)]
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda text: write(self.path, text), texts * 4))
        self.assertIn(self.path.read_bytes(), texts)
        self.assertEqual(self.names(), ["note.md"])

    def test_nothing_is_left_when_it_fails(self):
        self.path.mkdir()
        with self.assertRaises(OSError):
            write(self.path, b"text")
        self.assertEqual(self.names(), ["note.md"])


if __name__ == "__main__":
    unittest.main()
