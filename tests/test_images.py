# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries which lines show an image, and which show a note as a link. Run it with
python -m unittest tests/test_images.py"""

import unittest

from lull.markdown_spans import Image, Link, parse


def images(text):
    return [line.image for line in parse(text, lambda _language, _code: ())]


class Images(unittest.TestCase):
    def test_alone_on_its_line(self):
        self.assertEqual(images("![](a.png)"), [Image(0, 10, "a.png")])
        self.assertEqual(images("above\n![é](a.png)  "), [None, Image(0, 11, "a.png")])

    def test_two_lines_after_each_other(self):
        found = images("![](a.png)\n![](b.png)")
        self.assertEqual([image.target for image in found], ["a.png", "b.png"])

    def test_title_and_spaces(self):
        self.assertEqual(images('![](a.png "Title")')[0].target, "a.png")
        self.assertEqual(images("![](<my cat.png>)")[0].target, "my cat.png")

    def test_in_a_quote(self):
        self.assertEqual(images("> ![](a.png)"), [Image(2, 12, "a.png")])

    def test_not_among_text(self):
        for text in (
            "see ![](a.png)",
            "![](a.png) here",
            "- ![](a.png)",
            "`![](a.png)`",
        ):
            self.assertEqual(images(text), [None])


class Notes(unittest.TestCase):
    """![](plan.md) shows as a link."""

    def shown(self, text):
        (line,) = parse(text, lambda _language, _code: ())
        self.assertIsNone(line.image)
        self.assertNotIn("dim", [span.kind for span in line.spans])
        hidden = {
            column
            for span in line.spans
            if span.kind == "mark"
            for column in range(span.start, span.end)
        }
        left = "".join(sign for i, sign in enumerate(text) if i not in hidden)
        return left, line.links

    def test_its_text(self):
        link = Link(3, 24, "work/plan.md#x", "Pé")
        self.assertEqual(self.shown("é: ![Pé](work/plan.md#x)"), ("é: Pé", (link,)))

    def test_its_address_if_it_has_no_text(self):
        link = Link(0, 12, "plan.md", "plan.md")
        self.assertEqual(self.shown("![](plan.md)"), ("plan.md", (link,)))
        self.assertEqual(self.shown("![](<my plan.md>)")[0], "my plan.md")
        self.assertEqual(self.shown('![](plan.md "Title")')[0], "plan.md")

    def test_not_an_image(self):
        for target in ("a.png", "a.md.png", "a.png#b.md"):
            (line,) = parse(f"![]({target})", lambda _language, _code: ())
            self.assertEqual((line.image.target, line.links), (target, ()))


if __name__ == "__main__":
    unittest.main()
