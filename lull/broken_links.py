# SPDX-License-Identifier: GPL-3.0-or-later
"""Finds the links that changes in the Files tab would break, before they are made, and
the addresses that would keep them working. Does the same for a note that gets a name."""

import os
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, unquote

from lull.files import find_notes, has_ending, note_path, quoted, read, short
from lull.image_moves import ON_THE_WEB, addresses_in, goes, journeys, where


class Broken(NamedTuple):
    """Notes are where they will be after the changes."""

    # For each note, its new addresses by the old ones:
    fixes: dict[Path, dict[str, str]]
    fixable: dict[Path, int]  # how many links of each note that corrects
    lost: dict[Path, int]  # how many nothing can correct


def find_broken(root, changes, open_texts, corrected):
    """Links and images that would lead nowhere, or to something else. changes are those
    of file_changes.py. open_texts has the texts of open notes by path. corrected has the
    addresses that Lull corrects anyway, for the new path of each note.

    Links that lead nowhere already don't count."""
    gone = [*(origin for origin, _ in changes.moves), *changes.trash]
    names = {name for path in gone for name in (path.name, path.stem)}
    names = {one for name in names for one in (name, quote(name), quoted(name))}
    broken = Broken({}, {}, {})
    arriving = _arriving(changes)
    stay = [
        (note, changes.relocate(note), None)
        for note in find_notes(root)
        if not goes(note, changes)
    ]
    copies = [journey for journey in journeys(changes) if journey[2]]
    for note, new, copied_from in stay + copies:
        # What is on disk counts too, because that is what gets corrected there.
        # A copy is made of what is on disk.
        texts = [_text(note)]
        if not copied_from and note in open_texts:
            texts.insert(0, open_texts[note])
        # Only a note that moves can have broken links to what stays where it is.
        if new.parent == note.parent and not any(
            name in text for name in names for text in texts
        ):
            continue
        addresses = []
        for text in texts:
            known = set(addresses)
            found = [address for _, _, address in addresses_in(text)]
            addresses += [address for address in found if address not in known]
        for address in addresses:
            target = _target(address, note)
            if not target or address in corrected.get(new, ()):
                continue
            after = where(target, changes, copied_from)
            if after == target and goes(target, changes):
                _count(broken.lost, new)
            elif not _leads_to(address, new, after):
                # A link's file is somewhere else too, where its addresses are right.
                if note.is_symlink():
                    _count(broken.lost, new)
                    continue
                _count(broken.fixable, new)
                fixed = _corrected(address, target, after, new, arriving)
                broken.fixes.setdefault(new, {})[address] = fixed
    return broken


def name_links(text, root, path, moves, images=False):
    """The text of a note that gets its name, and with that its path. Until then its links
    start in the vault's root. moves has the images that go along with it.
    images also corrects the addresses of images."""
    before = Path(os.path.abspath(root), path.name)
    moved = dict(moves)
    for start, end, address in reversed(list(addresses_in(text, images=images))):
        target = _target(address, before)
        if not target:
            continue
        after = moved.get(target, target)
        if not _leads_to(address, path, after):
            fixed = _corrected(address, target, after, path)
            text = text[:start] + fixed + text[end:]
    return text


def _count(counts, note):
    counts[note] = counts.get(note, 0) + 1


def _target(address, note):
    """The file or folder that it leads to now, or None."""
    name = unquote(address.partition("#")[0])
    if not name or ON_THE_WEB.match(address):
        return None
    try:
        target = note_path(note.parent, name)
        return target if target.exists() else None
    except (OSError, ValueError, RuntimeError):  # such as ~ and an unknown user
        return None


def _leads_to(address, note, target):
    name = unquote(address.partition("#")[0])
    path = Path(os.path.abspath(note.parent / Path(name).expanduser()))
    return target in (path, path.with_name(f"{path.name}.md"))


def _corrected(address, target, after, note, arriving=()):
    """The new address, written like the old one: with or without .md, and from the note,
    the home folder or the top."""
    name, sign, heading = address.partition("#")
    name = unquote(name)
    path = after
    without = after.with_suffix("")
    if (
        after.suffix == ".md"
        and Path(name).name != target.name
        # Without .md, these would mean something else.
        and not has_ending(without.name)
        and not without.exists()
        and without not in arriving
    ):
        path = without
    if name.startswith("~"):
        new = short(path)
    elif os.path.isabs(name):
        new = str(path)
    else:
        new = os.path.relpath(path, note.parent)
    if name.endswith("/"):
        new += "/"
    return quoted(new) + sign + heading


def _arriving(changes):
    pairs = *changes.moves, *changes.copies
    return {target for _, target in pairs} | {target for target, _ in changes.new}


def _text(path):
    try:
        return (read(path) or b"").decode()
    except (OSError, UnicodeDecodeError):
        return ""


def describe(what, counts, root):
    """Such as "correct 3 links in  a.md and b.md", in one line whatever the number of
    notes."""
    count = sum(counts.values())
    names = [str(note.relative_to(root)) for note in sorted(counts)]
    if len(names) > 3:
        names = [*names[:2], f"{len(names) - 2} more notes"]
    places = " and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names)
    return f"{what} {count} link{'s' if count != 1 else ''} in  {places}"
