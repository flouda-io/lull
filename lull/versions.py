# SPDX-License-Identifier: GPL-3.0-or-later
"""Keeps every version of a note that was written, as a tree, and text that would be gone
after a save. Each is a whole file of its own, compressed, so that one that got damaged
can't break the others."""

import fcntl
import gzip
import json
import shutil
import time
import zlib
from contextlib import contextmanager
from typing import NamedTuple

from lull.files import as_text, fingerprint, read, write

MOST = 1000  # for each note


class Damaged(Exception):
    """The history made no sense. It was put aside, under the name in the message."""


class Version(NamedTuple):
    number: int  # 0 is what the file had before Lull wrote it for the first time
    parent: int | None  # the version it was made from. None if that is gone too
    when: int  # in seconds since 1970
    content: str  # its fingerprint


class Tree(NamedTuple):
    versions: list[Version]  # the oldest one first
    current: int | None  # the one that the file has


EMPTY = Tree([], None)


class Versions:
    """place is where Lull keeps what belongs to the note, see profile.py. All of this
    raises OSError if the disk doesn't want to."""

    def __init__(self, place):
        self._place = place
        self._folder = place / "versions"
        self._json = self._folder / "tree.json"

    def load(self):
        """Raises Damaged once. After that, the history is empty."""
        data = read(self._json)
        if data is None:
            return EMPTY
        try:
            found = json.loads(data)
            versions = [Version(**one) for one in found["versions"]]
            tree = Tree(versions, found["current"])
            _check(tree)
        except (ValueError, TypeError, KeyError) as error:
            aside = self._folder.with_name(f"versions-damaged-{time.time_ns()}")
            self._folder.rename(aside)
            raise Damaged(str(aside)) from error
        return tree

    def record(self, data, when=None, original=False, base=None):
        """The file has this content now, since when. Without a time, since just now.
        original is for what it had before Lull changed it. base is the number of the
        version it was made from, if that is not the current one."""
        with self._locked():
            tree = self.load()
            content = fingerprint(data)
            same = [one.number for one in tree.versions if one.content == content]
            if tree.current in same:
                return
            if same:
                # An earlier one was written again, so go on from there.
                self._store(Tree(tree.versions, same[-1]))
                return
            first = original and not tree.versions
            self._add(tree, data, when, base, number=0 if first else None)

    def record_unwritten(self, data, base=None):
        """Keep text that the file never had. It becomes a branch from base, or from the
        current version, which stays the current one."""
        with self._locked():
            tree = self.load()
            content = fingerprint(data)
            if all(one.content != content for one in tree.versions):
                self._add(tree, data, None, base, current=tree.current)

    def _add(self, tree, data, when, base, number=None, current=None):
        """Without current, the new version is the current one."""
        if number is None:
            number = max((one.number for one in tree.versions), default=0) + 1
        when = int(time.time() if when is None else when)
        self._folder.mkdir(exist_ok=True)
        write(self._file(number), gzip.compress(data, mtime=0))
        known = any(one.number == base for one in tree.versions)
        parent = base if known else tree.current
        version = Version(number, parent, when, fingerprint(data))
        current = number if current is None else current
        tree, dropped = _shorten(Tree([*tree.versions, version], current))
        self._store(tree)
        for one in dropped:
            self._file(one.number).unlink(missing_ok=True)

    def data(self, version):
        """What the file had then. Raises OSError too if it is damaged."""
        try:
            data = gzip.decompress(self._file(version.number).read_bytes())
        except (EOFError, ValueError, zlib.error) as error:
            raise OSError(0, "this version is damaged") from error
        if fingerprint(data) != version.content:
            raise OSError(0, "this version is damaged")
        return data

    def text(self, version):
        """What data() returns, as text. Raises OSError if it is not text."""
        try:
            return as_text(self.data(version))
        except UnicodeDecodeError as error:
            raise OSError(0, "it is not text") from error

    def clear(self):
        """Delete all of them, and damaged ones that were put aside."""
        with self._locked():
            self._json.unlink(missing_ok=True)  # first, so that no half tree is left
            for folder in self._place.glob("versions*/"):
                shutil.rmtree(folder)

    def _file(self, number):
        return self._folder / f"{number}.md.gz"

    def _store(self, tree):
        everything = {
            "current": tree.current,
            "versions": [one._asdict() for one in tree.versions],
        }
        write(self._json, json.dumps(everything, indent=1).encode())

    @contextmanager
    def _locked(self):
        """Another window may have the same note. Nobody needs this for long."""
        self._place.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self._place / "history-lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield


def _check(tree):
    numbers = set()
    for one in tree.versions:
        whole = isinstance(one.number, int) and isinstance(one.when, int)
        # A parent always comes first, so nothing can be its own ancestor.
        known = one.parent is None or one.parent in numbers
        if not whole or not known or one.number in numbers:
            raise ValueError("not a tree")
        numbers.add(one.number)
    if tree.current not in numbers:
        raise ValueError("no current version")


def _shorten(tree):
    """Without the oldest ones that are too many, but never without the current one.
    Returns the new tree, and what is not in it any more."""
    versions, dropped = list(tree.versions), []
    while len(versions) > MOST:
        oldest = next(one for one in versions if one.number != tree.current)
        versions = [
            one._replace(parent=oldest.parent) if one.parent == oldest.number else one
            for one in versions
            if one is not oldest
        ]
        dropped.append(oldest)
    return Tree(versions, tree.current), dropped
