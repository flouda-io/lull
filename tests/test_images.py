# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries which lines show an image. Run it with
python -m unittest tests/test_images.py"""

import unittest

from lull.markdown_spans import Image, parse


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


if __name__ == "__main__":
    unittest.main()
