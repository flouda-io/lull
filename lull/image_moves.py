# SPDX-License-Identifier: GPL-3.0-or-later
"""Keeps the images of a note when it goes to another folder: in the Files tab, or when
it gets a name. Until then its paths start in the vault's root. Also finds and corrects
addresses in a text, for broken_links.py too."""

import os
import re
import shutil
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, unquote

from lull.files import find_notes, read
from lull.markdown_spans import parse

FOLDER = "attachments"  # where pasted images go
ON_THE_WEB = re.compile(r"[a-z][a-z0-9+.-]*:", re.IGNORECASE)


class Following(NamedTuple):
    """What images need when notes are moved or copied in the Files tab."""

    moves: list[tuple[Path, Path]]  # of images
    # For each note, its new addresses by the old ones:
    fixes: dict[Path, dict[str, str]]


def follow(root, changes, open_texts):
    """changes are those of file_changes.py, before they are applied. open_texts has the
    texts of open notes by path, because they can have images that are not saved yet.

    Pasted images move along with their note, unless another note shows them too. Any
    other image stays, and the note needs its new address."""
    moves, fixes = [], {}
    taken = {target for _, target in (*changes.moves, *changes.copies)}
    taken |= {target for target, _ in changes.new}
    for old, new, copied_from in journeys(changes):
        texts = [_content(old).decode(errors="replace"), open_texts.get(old, "")]
        found = {
            address: path
            for text in texts
            for (_, _, path), address in _with_addresses(text, old.parent)
        }
        for address, path in found.items():
            if path in changes.trash:
                continue
            after = where(path, changes, copied_from)
            if after == path:
                after = dict(moves).get(path, path)  # it went along with another note
            here = os.path.relpath(after, new.parent)
            if here == os.path.relpath(path, old.parent):
                continue
            place = new.parent / FOLDER / path.name
            if not copied_from and (path, place) in moves:
                continue  # the same image, written in another way
            stays = copied_from or after != path or not _was_pasted(path, old.parent)
            if not stays and place not in taken and not os.path.lexists(place):
                others = [text for note, text in open_texts.items() if note != old]
                if not _shared({path}, root, others, but=old):
                    moves.append((path, place))
                    taken.add(place)
                    continue
            if goes(path, changes):
                continue
            fixes.setdefault(new, {})[address] = quote(here)
    return Following(moves, fixes)


def correct(text, addresses):
    """The text with new addresses for some of its links and images."""
    for start, end, address in reversed(list(addresses_in(text))):
        if address in addresses:
            text = text[:start] + addresses[address] + text[end:]
    return text


def journeys(changes):
    """Each note that gets another path: from where, to where, and for a copy also which
    line of the list was copied, and to where."""
    seen = set()
    for origin, _ in changes.moves:
        for note in _notes_in(origin):
            if note not in seen and not goes(note, changes):
                seen.add(note)
                yield note, changes.relocate(note), None
    for origin, target in changes.copies:
        for note in _notes_in(origin):
            new = target / note.relative_to(origin)
            yield note, new, (origin, target)


def _notes_in(origin):
    """A link is left out: its file is somewhere else too, where the paths are right."""
    if origin.is_symlink():
        return []
    notes = find_notes(origin) if origin.is_dir() else [origin]
    return [note for note in notes if note.suffix == ".md" and not note.is_symlink()]


def goes(path, changes):
    """Does it go to the trash? Not if it moves out of a folder that does."""
    stays = changes.relocate(path) == path
    return stays and any(one == path or one in path.parents for one in changes.trash)


def where(path, changes, copied_from):
    """Where a file is after the changes, as seen from a note that went along."""
    if copied_from:
        origin, target = copied_from
        if origin in path.parents:
            return target / path.relative_to(origin)
    return changes.relocate(path)


def _with_addresses(text, folder):
    images = list(images_in(text))
    addresses = {start: address for start, _, address in images}
    return [(found, addresses[found[0]]) for found in _files(images, folder)]


class ImageMoves:
    """root is the vault, and folder is where the note is going. others are the texts of
    other open notes. text has the right paths, once copy() and finish() are done.

    Pasted images move along, unless another note shows them too."""

    def __init__(self, text, root, folder, others):
        self.text = text
        self.moves = []  # pairs of paths, of images
        self._copied = []
        if os.path.abspath(root) == os.path.abspath(folder):
            return
        found = list(images_in(text))
        pasted = {path for *_, path in _files(found, root) if _was_pasted(path, root)}
        shared = _shared(pasted, root, others) if pasted else set()
        for start, end, path in reversed(list(_files(found, root))):
            new = Path(folder, FOLDER, path.name)
            if path in pasted - shared and not new.exists():
                if (path, new) not in self.moves:
                    self.moves.append((path, new))
                continue  # from the note it looks the same as before
            target = quote(os.path.relpath(path, folder))
            self.text = self.text[:start] + target + self.text[end:]

    def copy(self):
        """Before the note is written. Raises OSError."""
        for old, new in self.moves:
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
            for old, _ in self.moves:
                old.unlink(missing_ok=True)
        except OSError as error:
            return f"its images are still in {FOLDER} too, {error.strerror}"
        return ""


def images_in(text):
    return addresses_in(text, links=False)


def addresses_in(text, links=True, images=True):
    """Where the address of each link and image starts and ends, and the address."""
    offset = 0
    for line in parse(text, lambda _language, _code: ()):
        for start, end, target, image in line.addresses:
            if images if image else links:
                yield offset + start, offset + end, target
        offset += len(line.text) + 1


def _files(images, root):
    """The same, with the file instead of the address. Only for those that have one, and
    whose address depends on where the note is."""
    for start, end, target in images:
        name = unquote(target)
        if ON_THE_WEB.match(target) or os.path.isabs(name):
            continue
        path = Path(os.path.abspath(Path(root, name)))
        if path.is_file():
            yield start, end, path


def _was_pasted(path, root):
    return path.parent == Path(os.path.abspath(root), FOLDER)


def _shared(paths, root, others, but=None):
    """Those whose name is in another note too."""
    shared = set()
    texts = [other.encode() for other in others]
    for place in [None, *find_notes(root)]:
        if place and place == but:
            continue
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
