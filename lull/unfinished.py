# SPDX-License-Identifier: GPL-3.0-or-later
"""Puts files back after a crash in the middle of file_changes.apply(). While that moves
them, they are in a hidden folder and have only a number for a name. So it writes down
here first what each of them is."""

import fcntl
import json
import os
import shutil
from contextlib import suppress
from pathlib import Path
from typing import NamedTuple

PREFIX = ".lull-"  # of the hidden folder
PLAN = "moves.json"  # in there
ASIDE = "aside"  # what is in the way of something for a moment
COPY = "copy-"  # before the number of a copy that has not arrived yet


class _Item(NamedTuple):
    place: Path  # where it waits
    origin: Path
    target: Path | None  # None if it goes to the trash
    identity: list | None  # tells it from other files that have its name by now


class Plan:
    """What is in one hidden folder. It is locked as long as this exists, so that another
    window can tell a crash from changes that are still going on."""

    def __init__(self, waiting):
        self._waiting = waiting
        self._file = (waiting / PLAN).open("x")
        try:
            fcntl.flock(self._file, fcntl.LOCK_EX)
        except OSError:
            self.close()
            raise

    def write(self, root, leaving):
        """leaving has the origin and the target of what gets the names 0, 1, 2... Call
        this before anything moves."""
        items = [
            (
                os.path.relpath(origin, root),
                target and os.path.relpath(target, root),
                _identity(origin),
            )
            for origin, target in leaving
        ]
        json.dump(items, self._file)
        self._file.flush()
        os.fsync(self._file.fileno())
        for folder in (self._waiting, root):
            _sync_folder(folder)

    def close(self):
        """Forget it, unless something still waits there."""
        with suppress(OSError):
            if os.listdir(self._waiting) == [PLAN]:
                (self._waiting / PLAN).unlink()
        self._file.close()


def recover(root):
    """Undo what a crash left half done in this folder. Returns what there is to say
    about it, or ""."""
    restored, left = 0, []
    try:
        folders = sorted(path for path in root.glob(f"{PREFIX}*") if path.is_dir())
    except OSError:
        return ""
    for waiting in folders:
        try:
            count, done = _recover(root, waiting)
        except (OSError, ValueError, TypeError):
            count, done = 0, False
        restored += count
        if not done:
            left.append(waiting.name)
    said = []
    if restored:
        files = "1 file or folder" if restored == 1 else f"{restored} files and folders"
        said.append(f"changes to the files were interrupted, so {files} went back")
    if left:
        said.append(f"files from interrupted changes are still in {', '.join(left)}")
    return "; ".join(said)


def _recover(root, waiting):
    """Returns how many went back, and whether nothing is left to do."""
    try:
        file = (waiting / PLAN).open()
    except FileNotFoundError:
        # Without a plan, there is no telling what the numbers were. It can also be
        # empty, when another window has only just made it.
        return 0, not os.listdir(waiting)
    with file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0, True  # another window is busy with it
        try:
            if not os.path.samestat(os.fstat(file.fileno()), (waiting / PLAN).stat()):
                return 0, True
        except FileNotFoundError:
            return 0, True  # that window finished meanwhile
        text = file.read()
        try:
            found = json.loads(text)
        except ValueError:
            found = []  # nothing moves before all of it is written
        items = [
            _Item(
                waiting / str(number),
                root / origin,
                root / target if target else None,
                identity,
            )
            for number, (origin, target, identity) in enumerate(found)
        ]
        restored = _put_back(items, waiting / ASIDE)
        # Copies can go: what they were made from is still there.
        for place in waiting.glob(f"{COPY}*"):
            if _is_folder(place):
                shutil.rmtree(place)
            else:
                place.unlink()
        if os.listdir(waiting) != [PLAN]:
            return restored, False
        (waiting / PLAN).unlink()
        waiting.rmdir()
    return restored, True


def _put_back(items, aside):
    """Can itself be interrupted, and done again. Returns how many went back."""
    # Everything that arrived waits again first, the deepest first, as in apply().
    arrived = []
    for item in items:
        if os.path.lexists(item.place) or _is(item, item.origin):
            continue
        for path in (aside, item.target):
            if path and _is(item, path):
                arrived.append((path, item.place))
                break
    for path, place in sorted(arrived, key=lambda one: _depth(one[0]), reverse=True):
        path.rename(place)

    restored = 0
    for item in sorted(items, key=lambda one: _depth(one.origin)):
        if os.path.lexists(item.place):
            item.origin.parent.mkdir(parents=True, exist_ok=True)
            item.place.rename(_free(item.origin, item.place))
            restored += 1
    return restored


def _free(path, place):
    """This path for what waits in place, or one beside it if something else has it by
    now. An empty folder is no problem, because renaming a folder replaces it."""
    if _is_folder(place) and _is_folder(path) and not os.listdir(path):
        return path
    free, number = path, 1
    while os.path.lexists(free):
        free = path.with_name(f"{path.stem}-{number}{path.suffix}")
        number += 1
    return free


def _is_folder(path):
    return path.is_dir() and not path.is_symlink()


def _is(item, path):
    return item.identity is not None and _identity(path) == item.identity


def _identity(path):
    try:
        found = path.lstat()
    except OSError:
        return None
    return [found.st_dev, found.st_ino]


def _sync_folder(folder):
    """So that the plan is there after a power failure too, where that is possible."""
    with suppress(OSError):
        opened = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(opened)
        finally:
            os.close(opened)


def _depth(path):
    return len(path.parts)
