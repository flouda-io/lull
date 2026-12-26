# SPDX-License-Identifier: GPL-3.0-or-later
"""Turns an edited list of files into changes on disk. Only explorer.py uses this.

Each line of the list has an origin: the file or folder it stood for when it was
read from disk, or None for a new line. A line that says something else than its
origin is a rename or a move, and an origin without a line goes to the trash.
"""

import errno
import os
import shutil
import tempfile
from pathlib import Path
from typing import NamedTuple

from lull.files import has_ending
from lull.unfinished import ASIDE, COPY, PREFIX, Plan

INDENT = 4  # spaces for each folder that a line is in


class Problem(Exception):
    """The list can't be understood. Nothing was changed."""


class Changes(NamedTuple):
    moves: list[tuple[Path, Path]]  # the deepest origins first
    copies: list[tuple[Path, Path]]
    trash: list[Path]
    new: list[tuple[Path, bool]]  # and whether it is a folder
    targets: dict[int, Path]  # what each line of the list will stand for

    @property
    def size(self):
        return len(self.moves) + len(self.copies) + len(self.trash) + len(self.new)

    def describe(self, root):
        def short(path):
            return str(path.relative_to(root))

        lines = [f"trash  {short(path)}" for path in self.trash]
        for origin, target in sorted(self.moves):
            if origin.parent == target.parent:
                lines.append(f"rename  {short(origin)} → {target.name}")
            else:
                lines.append(f"move  {short(origin)} → {short(target)}")
        lines += [f"copy  {short(one)} → {short(two)}" for one, two in self.copies]
        lines += [
            f"new  {short(path)}{'/' if folder else ''}" for path, folder in self.new
        ]
        return lines

    def along(self, moves):
        """The same, with more files that move."""
        everything = [*self.moves, *moves]
        everything.sort(key=lambda move: _depth(move[0]), reverse=True)
        return self._replace(moves=everything)

    def relocate(self, path):
        """Where a path is after these changes."""
        for origin, target in self.moves:
            if path == origin or origin in path.parents:
                return target / path.relative_to(origin)
        return path


class _Line(NamedTuple):
    origin: Path | None
    target: Path
    folder: bool
    parent: int | None  # the index of the line of its folder
    rides: bool  # does it get there just by staying in its folder?


# --- understanding the list


def find_changes(root, texts, origins, shown):
    """shown says for everything that was read from disk whether it is a folder."""
    lines, rows = _read_lines(root, texts, origins, shown)
    by_origin = {}
    for index, line in enumerate(lines):
        if line.origin:
            by_origin.setdefault(line.origin, []).append(index)

    kept = set()  # the line that is the original, when there are copies too
    gone, moves, copies = set(), [], []
    for origin in sorted(shown, key=_depth):
        indexes = by_origin.pop(origin, [])
        still = [
            index
            for index in indexes
            if lines[index].rides
            and (lines[index].parent is None or lines[index].parent in kept)
        ]
        others = [index for index in indexes if not lines[index].rides]
        if still:
            kept.add(still[0])
        elif others:
            first = others.pop(0)
            kept.add(first)
            moves.append((origin, lines[first].target))
        else:
            gone.add(origin)
        copies += [(origin, lines[index].target) for index in others]
    # The rest is from folders that were closed again, so the original stays there.
    for origin, indexes in by_origin.items():
        copies += [
            (origin, lines[index].target) for index in indexes if not lines[index].rides
        ]

    moves.sort(key=lambda move: _depth(move[0]), reverse=True)
    trash = sorted(path for path in gone if path.parent not in gone)
    new = [(line.target, line.folder) for line in lines if not line.origin]
    changes = Changes(moves, copies, trash, new, rows)
    _check_free(changes)
    return changes


def _read_lines(root, texts, origins, shown):
    lines, rows = [], {}
    parents = [(root, root, None)]  # the origin, target and index of open folders
    seen = set()
    for row, (text, origin) in enumerate(zip(texts, origins, strict=True)):
        name = text.strip()
        if not name:
            continue
        text = text.expandtabs(INDENT)
        depth, rest = divmod(len(text) - len(text.lstrip()), INDENT)
        if rest or depth >= len(parents):
            raise Problem(f"{name} is indented, but not in a folder")
        del parents[depth + 1 :]
        parent_origin, parent_target, parent = parents[depth]

        if origin:
            folder = shown[origin] if origin in shown else origin.is_dir()
        else:
            folder = name.endswith("/")
        if origin and not folder and name.endswith("/"):
            raise Problem(f"{name} is a file, so it can't end in /")
        target = parent_target / _clean_name(name, origin, folder)
        if target in seen:
            raise Problem(f"two lines are called {target.name}")
        seen.add(target)
        rides = (
            origin is not None
            and origin.parent == parent_origin
            and target == parent_target / origin.name
        )
        rows[row] = target
        if folder:
            parents.append((origin, target, len(lines)))
        lines.append(_Line(origin, target, folder, parent, rides))
    return lines, rows


def _clean_name(name, origin, folder):
    name = name.rstrip("/")
    if any(part in ("", ".", "..") for part in name.split("/")):
        raise Problem(f"not a usable name: {name or '/'}")
    if folder or (origin and name == origin.name) or has_ending(name):
        return name
    return name + (origin.suffix if origin else ".md")


def _check_free(changes):
    """Refuse to put anything where something else is."""
    leaving = {origin for origin, _ in changes.moves} | set(changes.trash)
    targets = [target for _, target in (*changes.moves, *changes.copies)]
    targets += [target for target, _ in changes.new]
    for target in targets:
        if os.path.lexists(target) and leaving.isdisjoint((target, *target.parents)):
            raise Problem(f"{target.name} already exists there")


def _depth(path):
    return len(path.parts)


# --- changing the disk


def apply(root, changes, trash):
    """Raises OSError if something goes wrong, after putting everything back that it
    can. trash(path) must raise OSError too.

    Everything that moves waits in a hidden folder first. That way names can be
    swapped, and folders can change places with what is in them. What goes to the trash
    waits there too, because only the trash can't be undone: it comes last.

    After a crash, recover() puts it all back."""
    waiting = Path(tempfile.mkdtemp(prefix=PREFIX, dir=root))
    try:
        plan = Plan(waiting)
    except OSError:
        waiting.rmdir()
        raise
    moved, made, copied, trashed = [], [], [], []

    def move(path, target):
        # Renaming would replace a file without a word.
        if os.path.lexists(target):
            text = f"{target.name} already exists"
            raise FileExistsError(errno.EEXIST, text)
        path.rename(target)
        moved.append((path, target))

    def trash_from_its_place(place, origin):
        """The trash remembers where something was, to restore it. So it goes back
        there for a moment, and whatever has that place now steps aside."""
        folders = []
        aside = waiting / ASIDE
        try:
            _make_folders(origin.parent, folders)
            taken = os.path.lexists(origin)
            if taken:
                origin.rename(aside)
            place.rename(origin)
            try:
                trash(origin)
                trashed.append(origin.name)
            except OSError:
                origin.rename(place)
                raise
            finally:
                if taken:
                    aside.rename(origin)
        finally:
            for folder in reversed(folders):
                folder.rmdir()

    try:
        arriving = []
        for number, (origin, target) in enumerate(changes.copies):
            place = waiting / f"{COPY}{number}"
            copied.append(place)
            _copy(origin, place)
            arriving.append((target, place, False))

        # The deepest first, so that everything gets out of a folder before it goes.
        leaving = [*changes.moves, *((path, None) for path in changes.trash)]
        leaving.sort(key=lambda one: _depth(one[0]), reverse=True)
        plan.write(root, leaving)
        unwanted = []
        for number, (origin, target) in enumerate(leaving):
            place = waiting / str(number)
            if target:
                move(origin, place)
                arriving.append((target, place, False))
            elif os.path.lexists(origin):
                move(origin, place)
                unwanted.append((place, origin))

        arriving += [(target, None, folder) for target, folder in changes.new]
        for target, place, folder in sorted(arriving, key=lambda one: _depth(one[0])):
            _make_folders(target if folder else target.parent, made)
            if place:
                move(place, target)
            elif not folder:
                target.open("x").close()
                made.append(target)
        for place, origin in unwanted:
            trash_from_its_place(place, origin)
    except OSError as error:
        _put_back(moved, made)
        if trashed:
            names = ", ".join(trashed)
            text = f"{error.strerror or error} (already in the trash: {names})"
            raise OSError(text) from error
        raise
    finally:
        for place in copied:
            _remove_copy(place)
        plan.close()
        try:
            waiting.rmdir()
        except OSError:
            pass  # something could not be put back, so it must stay in there


def _copy(origin, target):
    if origin.is_dir() and not origin.is_symlink():
        shutil.copytree(origin, target, symlinks=True)
    else:
        shutil.copy2(origin, target, follow_symlinks=False)


def _make_folders(folder, made):
    missing = []
    while not folder.is_dir():
        missing.append(folder)
        folder = folder.parent
    for folder in reversed(missing):
        folder.mkdir()
        made.append(folder)


def _put_back(moved, made):
    for path, target in reversed(moved):
        if not os.path.lexists(target):
            continue  # in the trash
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if not os.path.lexists(path):
                target.rename(path)
        except OSError:
            pass  # go on, to put back as much as possible
    for path in reversed(made):
        try:
            if path.is_dir():
                path.rmdir()  # only works if it is empty
            else:
                path.unlink()
        except OSError:
            pass


def _remove_copy(place):
    """A copy that never got to its place."""
    try:
        if place.is_dir() and not place.is_symlink():
            shutil.rmtree(place)
        else:
            place.unlink(missing_ok=True)
    except OSError:
        pass
