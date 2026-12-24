# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries which emoji are suggested, and when. Run it with
python -m unittest tests/test_emoji.py"""

import unittest

import gi

gi.require_version("Gtk", "4.0")

from lull.emoji import TYPED, all_emoji, find_emoji, make_emoji

SOME = [
    make_emoji("😅", "grinning face with sweat", ["smile", "nervous"]),
    make_emoji("😍", "smiling face with heart-eyes", ["love"]),
    make_emoji("❤️", "red heart", ["love"]),
    make_emoji("❤️‍🔥", "heart on fire", ["burn"]),
    make_emoji("👍", "thumbs up", ["+1", "good"]),
    make_emoji("🔥", "fire", ["hot"]),
]


class Find(unittest.TestCase):
    def find(self, typed):
        return "".join(one.sign for one in find_emoji(SOME, typed))

    def test_the_closest_first(self):
        self.assertEqual(self.find(":fire"), "🔥❤️‍🔥")
        self.assertEqual(self.find(":heart"), "❤️❤️‍🔥😍")

    def test_every_word_counts(self):
        self.assertEqual(self.find(":sweat_smile"), "😅")
        self.assertEqual(self.find(":heart_eyes:"), "😍")
        self.assertEqual(self.find(":sweat_fire"), "")

    def test_keywords(self):
        self.assertEqual(self.find(":+1"), "👍")
        self.assertEqual(self.find(":LOV"), "❤️😍")

    def test_no_letters(self):
        self.assertEqual(self.find(":_"), "")


class Typed(unittest.TestCase):
    def test_at_the_start_of_a_word(self):
        for text in (":ta", "well :ta", "(:tada", "- **:tada:", ":+1"):
            self.assertIsNotNone(TYPED.search(text), text)

    def test_any_other_colon(self):
        for text in (
            ":",
            ":t",
            "a:tada",
            "10:30",
            "https://a",
            "`:new",
            "|:---",
            ":-)",
        ):
            self.assertIsNone(TYPED.search(text), text)

    def test_only_the_last_one_is_replaced(self):
        self.assertEqual(TYPED.search(":one: and :two")["typed"], ":two")


class FromGtk(unittest.TestCase):
    """GTK could change its list."""

    def test_no_skin_colors(self):
        found = "".join(one.sign for one in all_emoji())
        self.assertTrue(found)
        self.assertEqual([sign for sign in "🏻🏼🏽🏾🏿\0" if sign in found], [])
        self.assertTrue(all(one.sign for one in all_emoji()))

    def test_its_list(self):
        for typed, sign in (
            (":sweat_smile", "😅"),
            (":tada", "🎉"),
            (":+1", "👍"),
            (":rocket", "🚀"),
            (":victory", "✌️"),
        ):
            self.assertEqual(find_emoji(all_emoji(), typed)[0].sign, sign)


if __name__ == "__main__":
    unittest.main()
