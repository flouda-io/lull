# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries the search in all notes, in a temporary folder. Run it with
python -m unittest tests/test_vault_search.py"""

import re
import shutil
import tempfile
import unittest
from pathlib import Path

from lull.vault_search import MOST, NotePaths, find_hits, search


class VaultSearch(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="lull-test-"))
        self.addCleanup(shutil.rmtree, self.root)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path

    def groups(self, pattern, opened=(), paths=None):
        paths = paths or NotePaths(self.root)
        return [one for one in search(re.compile(pattern), opened, paths) if one]

    def shown(self, pattern, text):
        """The matched parts of each line, as the list shows them."""
        return [
            [hit.piece[start:end] for start, end, _ in hit.spans]
            for hit in find_hits(re.compile(pattern), text, MOST)
        ]

    def test_one_hit_for_each_line(self):
        text = "a cat, a cat\nno\n   the cat\n"
        self.assertEqual(self.shown("cat", text), [["cat", "cat"], ["cat"]])
        hits = find_hits(re.compile("cat"), text, MOST)
        self.assertEqual([hit.piece for hit in hits], ["a cat, a cat", "the cat"])
        self.assertEqual(hits[1].offset, text.rindex("cat"))

    def test_marks_the_right_letters(self):
        far = "ä" * 100 + " cat " + "b" * 500 + " cat\r\n"
        self.assertEqual(self.shown("cat", far), [["cat"]])
        self.assertEqual(self.shown("cat", "\tx\tcat\u2028cat"), [["cat", "cat"]])
        self.assertEqual(self.shown(r"cat\s+dog", "a cat\n dog\n"), [["cat"]])
        self.assertEqual(self.shown("x*", "abc"), [])

    def test_finds_notes_in_folders(self):
        first = self.write("b.md", "cat")
        second = self.write("work/deep/a.md", "cat")
        self.write("c.md", "dog")
        self.write("cat.txt", "cat")
        self.write(".hidden/d.md", "cat")
        self.write("broken.md", b"cat \xff")
        self.assertEqual([g.path for g in self.groups("cat")], [first, second])

    def test_open_notes_count_with_their_own_text(self):
        path = self.write("a.md", "old cat")
        opened = [("1", path, "new dog"), ("2", None, "a cat")]
        groups = self.groups("cat", opened)
        self.assertEqual([(g.note, g.path) for g in groups], [("2", None)])

    def test_same_paths_again(self):
        self.write("a.md", "cat")
        self.write("x/b.md", "cat")
        paths = NotePaths(self.root)
        half = search(re.compile("cat"), (), paths)
        next(half)
        self.assertEqual(len(self.groups("cat", paths=paths)), 2)
        self.assertEqual(len(self.groups("cat", paths=paths)), 2)

    def test_stops_at_the_limit(self):
        self.write("a.md", "cat\n" * (MOST - 1))
        self.write("b.md", "cat\n" * 5)
        self.write("c.md", "cat\n")
        found = [len(group.hits) for group in self.groups("cat")]
        self.assertEqual(found, [MOST - 1, 1])


if __name__ == "__main__":
    unittest.main()
