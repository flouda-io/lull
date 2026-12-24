# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries which links the Files tab would break, and how it corrects them. Run it with
python -m unittest tests/test_broken_links.py"""

import tempfile
import unittest
from pathlib import Path

from lull.broken_links import describe, find_broken, name_links
from lull.file_changes import Changes
from lull.image_moves import correct


class Broken(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.make("index.md", "[a](work/plan.md#x) [b](work/plan) [c](gone.md)")
        self.make(
            "work/plan.md", "[up](../index.md) [me](#x) [web](https://a.net/plan)"
        )
        self.make("work/other.md", "[p](plan.md) ![](a%20b.png)")
        self.make("work/a b.png", "")

    def make(self, name, text):
        path = self.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)

    def find(self, *moves, copies=(), trash=(), open_texts=None, corrected=None):
        moves = [(self.root / old, self.root / new) for old, new in moves]
        copies = [(self.root / old, self.root / new) for old, new in copies]
        changes = Changes(moves, copies, [self.root / name for name in trash], [], {})
        texts = {self.root / name: text for name, text in (open_texts or {}).items()}
        fine = {self.root / name: known for name, known in (corrected or {}).items()}
        return [
            {str(note.relative_to(self.root)): value for note, value in found.items()}
            for found in find_broken(self.root, changes, texts, fine)
        ]

    def test_another_name(self):
        fixes, fixable, lost = self.find(("work/plan.md", "work/new one.md"))
        self.assertEqual(
            fixes,
            {
                "index.md": {
                    "work/plan.md#x": "work/new%20one.md#x",
                    "work/plan": "work/new%20one",
                },
                "work/other.md": {"plan.md": "new%20one.md"},
            },
        )
        self.assertEqual(fixable, {"index.md": 2, "work/other.md": 1})
        self.assertEqual(lost, {})

    def test_another_folder(self):
        fixes, _, lost = self.find(("work/plan.md", "plan.md"))
        self.assertEqual(
            fixes,
            {
                "index.md": {"work/plan.md#x": "plan.md#x", "work/plan": "plan"},
                "work/other.md": {"plan.md": "../plan.md"},
                "plan.md": {"../index.md": "index.md"},
            },
        )
        self.assertEqual(lost, {})

    def test_a_whole_folder(self):
        self.make("list.md", "[all](work/)")
        fixes, *_ = self.find(("work", "job"))
        self.assertEqual(
            fixes,
            {
                "index.md": {
                    "work/plan.md#x": "job/plan.md#x",
                    "work/plan": "job/plan",
                },
                "list.md": {"work/": "job/"},
            },
        )

    def test_two_names_swapped(self):
        fixes, *_ = self.find(
            ("work/plan.md", "work/other.md"), ("work/other.md", "work/plan.md")
        )
        self.assertEqual(fixes["work/plan.md"], {"plan.md": "other.md"})

    def test_md_stays_where_it_is_needed(self):
        for name in ("work/v.new.md", "work.md"):  # a file .new, and a folder
            fixes, *_ = self.find(("work/plan.md", name))
            self.assertEqual(fixes["index.md"]["work/plan"], name)

    def test_from_the_top(self):
        self.make("top.md", f"[a]({self.root}/work/plan.md)")
        fixes, *_ = self.find(("work/plan.md", "plan.md"))
        self.assertEqual(
            fixes["top.md"], {f"{self.root}/work/plan.md": f"{self.root}/plan.md"}
        )

    def test_a_copy(self):
        fixes, fixable, lost = self.find(copies=[("work/plan.md", "plan.md")])
        self.assertEqual(fixes, {"plan.md": {"../index.md": "index.md"}})
        self.assertEqual((fixable, lost), ({"plan.md": 1}, {}))

    def test_a_copied_folder(self):
        fixes, *_ = self.find(copies=[("work", "a/b")])
        self.assertEqual(fixes, {"a/b/plan.md": {"../index.md": "../../index.md"}})

    def test_trash(self):
        self.assertEqual(self.find(trash=["work"]), [{}, {}, {"index.md": 2}])

    def test_a_note_that_leaves_a_folder_in_the_trash(self):
        _, fixable, lost = self.find(("work/plan.md", "plan.md"), trash=["work"])
        self.assertEqual(fixable, {"index.md": 2, "plan.md": 1})
        self.assertEqual(lost, {})

    def test_an_image(self):
        fixes, *_ = self.find(("work/a b.png", "work/c.png"))
        self.assertEqual(fixes, {"work/other.md": {"a%20b.png": "c.png"}})

    def test_what_lull_corrects_anyway(self):
        fixes, *_ = self.find(
            ("work/other.md", "other.md"),
            corrected={"other.md": {"a%20b.png": "work/a%20b.png"}},
        )
        self.assertEqual(fixes, {"other.md": {"plan.md": "work/plan.md"}})

    def test_text_that_is_not_saved(self):
        _, fixable, _ = self.find(
            ("work/plan.md", "work/new.md"),
            open_texts={"index.md": "", "work/other.md": "[a](plan.md) [b](plan)"},
        )
        self.assertEqual(fixable, {"index.md": 2, "work/other.md": 2})

    def test_a_link_to_a_note(self):
        (self.root / "linked.md").symlink_to(self.root / "index.md")
        fixes, _, lost = self.find(("work/plan.md", "work/new.md"))
        self.assertNotIn("linked.md", fixes)
        self.assertEqual(lost, {"linked.md": 2})


class Name(unittest.TestCase):
    """A note without a name gets one."""

    make = Broken.make

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.make("index.md", "")
        self.make("work/plan.md", "")
        self.make("attachments/a.png", "")

    def name(self, text, name, *moves):
        moves = [(self.root / old, self.root / new) for old, new in moves]
        return name_links(text, self.root, self.root / name, moves)

    def test_in_a_folder(self):
        text = "é [a](index.md#x) [b](index)\n[c](work/plan.md) [d](work/)"
        self.assertEqual(
            self.name(text, "work/new.md"),
            "é [a](../index.md#x) [b](../index)\n[c](plan.md) [d](./)",
        )

    def test_nothing_changes_in_the_root(self):
        text = "[a](index.md) [b](work/plan)"
        self.assertEqual(self.name(text, "new.md"), text)

    def test_others_stay(self):
        text = "[a](gone.md) [b](#x) [c](https://a.net) `[d](index.md)`"
        self.assertEqual(self.name(text, "work/new.md"), text)

    def test_images_are_not_its_job(self):
        text = "![](attachments/a.png)"
        self.assertEqual(self.name(text, "work/new.md"), text)

    def test_a_link_to_an_image(self):
        text = "[a](attachments/a.png)"
        image = "attachments/a.png"
        self.assertEqual(self.name(text, "work/new.md"), "[a](../attachments/a.png)")
        self.assertEqual(self.name(text, "work/new.md", (image, f"work/{image}")), text)


class Correct(unittest.TestCase):
    def test_it(self):
        text = (
            'é [a](x.md "x.md") ![x.md](<x.md>) `[a](x.md)`\n> [![](x.md)](y.md) x.md'
        )
        self.assertEqual(
            correct(text, {"x.md": "y.md", "y.md": "x.md"}),
            'é [a](y.md "x.md") ![x.md](y.md) `[a](x.md)`\n> [![](y.md)](x.md) x.md',
        )


class Describe(unittest.TestCase):
    def describe(self, *counts):
        root = Path("/vault")
        counts = {root / f"{i}.md": count for i, count in enumerate(counts)}
        return describe("correct", counts, root)

    def test_it(self):
        self.assertEqual(self.describe(1), "correct 1 link in  0.md")
        self.assertEqual(self.describe(1, 1), "correct 2 links in  0.md and 1.md")
        self.assertEqual(
            self.describe(1, 1, 1), "correct 3 links in  0.md, 1.md and 2.md"
        )
        self.assertEqual(
            self.describe(1, 1, 1, 1),
            "correct 4 links in  0.md, 1.md and 2 more notes",
        )


if __name__ == "__main__":
    unittest.main()
