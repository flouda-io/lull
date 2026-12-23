# SPDX-License-Identifier: GPL-3.0-or-later
"""Finds the images of a note, and makes room for them above their lines. Only files on
this computer: nothing is fetched from the web."""

import struct
from concurrent.futures import ThreadPoolExecutor
from typing import NamedTuple

from gi.repository import Gdk, GdkPixbuf, GLib

from lull.note_view import QUOTE_INDENT
from lull.text_layout import TextLayout

GAP = 6  # between an image and the text of its line
HIGHEST = 0.8  # compared to the note's height
_PNG = b"\x89PNG\r\n\x1a\n"

# Loading a big one takes a moment, and typing must not wait for it.
_loader = ThreadPoolExecutor(max_workers=2, thread_name_prefix="images")


class Picture:
    """One file. on_done is called when it is loaded, or when that failed."""

    def __init__(self, path, stamp, size, on_done):
        self.path, self.stamp = path, stamp
        self.width, self.height = size
        self.broken = False
        self._on_done = on_done
        self._texture = None
        self._loading = False

    @property
    def texture(self):
        """None until it is loaded. Asking for it starts that."""
        if not self._loading:
            self._loading = True
            _loader.submit(self._load)
        return self._texture

    def _load(self):
        try:
            texture = Gdk.Texture.new_from_filename(str(self.path))
        except GLib.Error:
            texture = None
        GLib.idle_add(self._finish, texture)

    def _finish(self, texture):
        self._texture = texture
        self.broken = texture is None
        self._on_done(self)
        return GLib.SOURCE_REMOVE


class Placed(NamedTuple):
    """An image as big as it is shown."""

    picture: Picture
    width: int
    height: int

    @property
    def room(self):
        return self.height + GAP


class ImageLayout(TextLayout):
    """find(target) says which file an address means, or None if it is no file.
    on_change is called when an image turns out to be broken."""

    def __init__(self, view, find, on_change):
        super().__init__(view)
        self._find = find
        self._on_change = on_change
        self._pictures = {}  # by address. None for one that can't be shown

    def place(self, line):
        """The image of this line, or None."""
        if not line.image:
            return None
        target = line.image.target
        if target not in self._pictures:
            self._pictures[target] = self._open(target)
        picture = self._pictures[target]
        if not picture or picture.broken:
            return None
        view = self._view
        scale = 1
        if view.get_width() > 0:  # the view asks again once it has a size
            margins = view.get_left_margin() + view.get_right_margin()
            room = view.get_width() - margins - len(line.bars) * QUOTE_INDENT
            highest = view.get_height() * HIGHEST
            scale = min(1, room / picture.width, highest / picture.height)
        width, height = picture.width * scale, picture.height * scale
        return Placed(picture, max(1, round(width)), max(1, round(height)))

    def apply(self, line, offset):
        """Make room above the text, which stays the same when the source shows."""
        placed = self.place(line)
        if placed:
            above = self._view.get_pixels_above_lines() + placed.room
            tag = self._tag("above", above, pixels_above_lines=above)
            self._apply(tag, offset, offset + len(line.text) + 1)

    def check(self):
        """Look at the files again. Returns whether any of them changed."""
        old = self._pictures
        self._pictures = {}
        for target, picture in old.items():
            _, stamp = self._look(target)
            if stamp != (picture and picture.stamp):
                continue  # place() opens it again
            self._pictures[target] = picture
        return len(self._pictures) < len(old)

    def _look(self, target):
        """Its path, and what tells one version of the file from another."""
        path = self._find(target)
        try:
            found = path.stat() if path and path.is_file() else None
        except (OSError, ValueError):
            found = None
        return path, found and (path, found.st_mtime_ns, found.st_size)

    def _open(self, target):
        path, stamp = self._look(target)
        size = stamp and _size(path)
        return Picture(path, stamp, size, self._on_done) if size else None

    def _on_done(self, picture):
        if picture.broken:
            self._on_change()
        else:
            self._view.queue_draw()


def _size(path):
    """Its width and height, without loading all of it. None if it is no image."""
    try:
        with path.open("rb") as file:
            start = file.read(24)
    except OSError:
        return None
    if start.startswith(_PNG) and len(start) == 24:
        size = struct.unpack(">II", start[16:])
    else:
        _, *size = GdkPixbuf.Pixbuf.get_file_info(str(path))
    return tuple(size) if min(size) > 0 else None
