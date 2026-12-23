# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries how pasted images are named. Run it with
python -m unittest tests/test_image_paste.py"""

import tempfile
import time
import unittest
from pathlib import Path

from lull.image_paste import new_path

NOW = time.strptime("2026-12-24 15:04:05", "%Y-%m-%d %H:%M:%S")


class NewPath(unittest.TestCase):
    def test_never_one_that_is_there(self):
        with tempfile.TemporaryDirectory() as folder:
            names = []
            for _ in range(3):
                path = new_path(Path(folder), NOW)
                path.touch()
                names.append(path.name)
        start = "pasted-image-20261224150405"
        self.assertEqual(names, [f"{start}.png", f"{start}-2.png", f"{start}-3.png"])


if __name__ == "__main__":
    unittest.main()
