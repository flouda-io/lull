# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries which plain website addresses become links. Run it with
python -m unittest tests/test_addresses.py"""

import unittest

from lull.addresses import find_addresses
from lull.markdown_spans import parse


def found(text):
    line = text.encode()
    return [line[a:b].decode() for a, b in find_addresses(line, 0, len(line))]


def parsed(text):
    return parse(text, lambda _language, _code: ())


def targets(text):
    return [link.target for line in parsed(text) for link in line.links]


class Find(unittest.TestCase):
    def test_plain(self):
        self.assertEqual(
            found("see https://a.net/b?c=d#e now"), ["https://a.net/b?c=d#e"]
        )
        self.assertEqual(found("http://localhost:8080"), ["http://localhost:8080"])
        self.assertEqual(
            found("www.a.net and HTTPS://b.net"), ["www.a.net", "HTTPS://b.net"]
        )

    def test_the_sentence_around_it(self):
        for text in (
            "https://a.net.",
            "https://a.net, b",
            "(https://a.net)",
            "https://a.net?!",
        ):
            self.assertEqual(found(text), ["https://a.net"])

    def test_brackets_of_its_own(self):
        self.assertEqual(found("(https://a.net/b_(c))"), ["https://a.net/b_(c)"])

    def test_other_letters(self):
        self.assertEqual(found("é https://a.net/é é"), ["https://a.net/é"])

    def test_not_an_address(self):
        for text in ("https://", "www.", "xhttps://a.net", 'href="https://a.net"'):
            self.assertEqual(found(text), [])


class InMarkdown(unittest.TestCase):
    def test_follows_it(self):
        self.assertEqual(targets("- https://a.net/b"), ["https://a.net/b"])
        self.assertEqual(targets("www.a.net"), ["http://www.a.net"])
        self.assertEqual(
            targets("| a |\n| --- |\n| https://a.net |"), ["https://a.net"]
        )

    def test_only_once_in_a_link(self):
        for text in (
            "<https://a.net>",
            "[b](https://a.net)",
            "[https://a.net](https://a.net)",
        ):
            self.assertEqual(targets(text), ["https://a.net"])

    def test_not_in_code(self):
        self.assertEqual(targets("`https://a.net`"), [])
        self.assertEqual(targets("```\nhttps://a.net\n```"), [])

    def test_in_bold_text(self):
        self.assertEqual(targets("**https://a.net**"), ["https://a.net"])

    def test_no_italic_inside(self):
        kinds = {span.kind for span in parsed("https://a.net/_b_/c")[0].spans}
        self.assertEqual(kinds, {"link_text"})


if __name__ == "__main__":
    unittest.main()
