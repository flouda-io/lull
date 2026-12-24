# SPDX-License-Identifier: GPL-3.0-or-later
"""Pastes an image from the clipboard: into a file next to the note, and as a line that
shows it. For a note without a name, the file goes into the vault's root."""

import threading
import time

from gi.repository import Gdk, GLib

from lull.files import write
from lull.image_moves import FOLDER


class ImagePaste:
    """window has note, folder, say and files_added."""

    def __init__(self, window):
        self._window = window

    def start(self, after=True):
        """Paste below the cursor's line, or above it. Returns False if there is no image
        in the clipboard. Text wins if there are both."""
        note = self._window.note
        clipboard = note.view.get_clipboard()
        if not _only_image(clipboard.get_formats()):
            return False
        folder = note.path.parent if note.path else self._window.folder
        # You can go on typing meanwhile, and the mark moves along.
        cursor = note.buffer.get_iter_at_mark(note.buffer.get_insert())
        mark = note.buffer.create_mark(None, cursor, True)

        def on_read(clipboard, result):
            try:
                texture = clipboard.read_texture_finish(result)
            except GLib.Error as error:
                self._window.say(f"can't paste the image: {error.message}")
                return
            if texture:
                arguments = texture, folder, finish
                threading.Thread(target=_save, args=arguments).start()

        def finish(path, problem):
            if problem:
                self._window.say(f"can't save the image: {problem}")
            else:
                self._insert(note, mark, after, f"![]({FOLDER}/{path.name})")
                self._window.files_added()
                self._window.say(f"image saved: {FOLDER}/{path.name}")
            return GLib.SOURCE_REMOVE

        clipboard.read_texture_async(None, on_read)
        return True

    def _insert(self, note, mark, after, text):
        """As a line of its own. An empty line is used for it."""
        buffer = note.buffer
        start = buffer.get_iter_at_mark(mark)
        buffer.delete_mark(mark)
        start.set_line_offset(0)
        end = start.copy()
        if not end.ends_line():
            end.forward_to_line_end()
        place = start.get_offset()
        buffer.begin_user_action()
        if not after:
            buffer.insert(start, f"{text}\n")
        elif buffer.get_text(start, end, True).strip():
            place = end.get_offset() + 1
            buffer.insert(end, f"\n{text}")
        else:
            buffer.delete(start, end)
            buffer.insert(start, text)
        buffer.end_user_action()
        if note is self._window.note:
            place += len(text) if note.vim.inserting else 0
            buffer.place_cursor(buffer.get_iter_at_offset(place))
            note.preview.flush()
            note.view.scroll_mark_onscreen(buffer.get_insert())


def _only_image(formats):
    kinds = formats.get_mime_types() or ()
    image = any(kind.startswith("image/") for kind in kinds)
    image = image or formats.contain_gtype(Gdk.Texture)
    text = any(kind.startswith("text/plain") for kind in kinds)
    return image and not text and not formats.contain_gtype(str)


def _save(texture, folder, finish):
    """In its own thread, because a big image takes a moment."""
    path = problem = None
    try:
        data = texture.save_to_png_bytes().get_data()
        folder = folder / FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        path = new_file(folder, time.localtime())
        try:
            write(path, data)
        except OSError:
            path.unlink(missing_ok=True)
            raise
    except OSError as error:
        problem = error.strerror
    GLib.idle_add(finish, path, problem)


def new_file(folder, now):
    """Make an empty file, so that no other paste gets the same one. Named after the time.
    A number follows if there is one from the same second."""
    name = time.strftime("pasted-image-%Y%m%d%H%M%S", now)
    path, count = folder / f"{name}.png", 1
    while True:
        try:
            path.touch(exist_ok=False)
            return path
        except FileExistsError:
            count += 1
            path = folder / f"{name}-{count}.png"
