# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries how colors are written down. Run it with
python -m unittest tests/test_colors.py"""

import unittest

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GtkSource", "5")

from gi.repository import Gdk

from lull.colors import to_hex


def color(red, green, blue):
    result = Gdk.RGBA()
    result.red, result.green, result.blue, result.alpha = red, green, blue, 1
    return result


class ToHex(unittest.TestCase):
    def test_normal_colors(self):
        self.assertEqual(to_hex(color(0, 0.5, 1)), "#0080ff")

    def test_too_vivid_colors_stay_valid(self):
        self.assertEqual(to_hex(color(-0.5, 0.486, 0.239)), "#007c3d")
        self.assertEqual(to_hex(color(0.506, 0.816, 1.22)), "#81d0ff")


if __name__ == "__main__":
    unittest.main()
