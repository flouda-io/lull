# SPDX-License-Identifier: GPL-3.0-or-later
"""Keeps the images of a note without a name when it gets one. Until then their paths
start in the vault's root, and after that in the folder of the note."""

import os
import re
import shutil
from pathlib import Path
from urllib.parse import quote, unquote

from lull.files import find_notes, read
from lull.markdown_spans import parse

FOLDER = "attachments"  # where pasted images go
_IMAGE = re.compile(r"!\[[^\]]*\]\((<[^>]*>|[^)\s]+)")
_ON_THE_WEB = re.compile(r"[a-z][a-z0-9+.-]*:", re.IGNORECASE)


class ImageMoves:
    """root is the vault, and folder is where the note is going. others are the texts of
    other open notes. text has the right paths, once copy() and finish() are done.

    Pasted images move along, unless another note shows them too."""

    def __init__(self, text, root, folder, others):
        self.text = text
        self._moves = []  # pairs of paths
        self._copied = []
        if os.path.abspath(root) == os.path.abspath(folder):
            return
        found = list(_images(text))
        pasted = {path for *_, path in _files(found, root) if _was_pasted(path, root)}
        shared = _shared(pasted, root, others) if pasted else set()
        for start, end, path in reversed(list(_files(found, root))):
            new = Path(folder, FOLDER, path.name)
            if path in pasted - shared and not new.exists():
                if (path, new) not in self._moves:
                    self._moves.append((path, new))
                continue  # from the note it looks the same as before
            target = quote(os.path.relpath(path, folder))
            self.text = self.text[:start] + target + self.text[end:]

    def copy(self):
        """Before the note is written. Raises OSError."""
        for old, new in self._moves:
            new.parent.mkdir(exist_ok=True)
            self._copied.append(new)
            shutil.copy2(old, new)

    def undo(self):
        """The note could not be written."""
        for new in self._copied:
            new.unlink(missing_ok=True)

    def finish(self):
        """The note is written, so the old ones can go. Returns what went wrong, or ""."""
        try:
            for old, _ in self._moves:
                old.unlink(missing_ok=True)
        except OSError as error:
            return f"its images are still in {FOLDER} too, {error.strerror}"
        return ""


def _images(text):
    """Where the address of each image starts and ends, and the address."""
    offset = 0
    for line in parse(text, lambda _language, _code: ()):
        for span in line.spans:
            image = span.kind == "dim" and _IMAGE.match(line.text, span.start, span.end)
            if image:
                start, end = image.span(1)
                yield offset + start, offset + end, image[1].strip("<>")
        offset += len(line.text) + 1


def _files(images, root):
    """The same, with the file instead of the address. Only for those that have one, and
    whose address depends on where the note is."""
    for start, end, target in images:
        name = unquote(target)
        if _ON_THE_WEB.match(target) or os.path.isabs(name):
            continue
        path = Path(os.path.abspath(Path(root, name)))
        if path.is_file():
            yield start, end, path


def _was_pasted(path, root):
    return path.parent == Path(os.path.abspath(root), FOLDER)


def _shared(paths, root, others):
    """Those whose name is in another note too."""
    shared = set()
    texts = [other.encode() for other in others]
    for place in [None, *find_notes(root)]:
        for text in texts if place is None else [_content(place)]:
            for path in paths - shared:
                names = path.name.encode(), quote(path.name).encode()
                if any(name in text for name in names):
                    shared.add(path)
    return shared


def _content(path):
    try:
        return read(path) or b""
    except OSError:
        return b""
