# SPDX-License-Identifier: GPL-3.0-or-later
"""Writes a note to its file, and what was there into its history. Knows nothing about
windows."""

import os
from functools import partial
from typing import NamedTuple

from lull.files import fingerprint, read, write
from lull.version_tree import Aside
from lull.versions import Damaged


class NotSaved(Exception):
    """The file is as it was. The message says why."""


class Saved(NamedTuple):
    problem: str  # what went wrong with the history or the images, or ""
    asides: list[Aside]  # those that the history could not take


def save(path, data, versions, known, force=False, base=None, asides=(), images=None):
    """Raises NotSaved if the file does not have the content with the fingerprint known,
    or is read-only, unless force is set. base is the version that data was made from, if it is not the
    current one. asides is text of this note that was never written: the history gets it,
    because nothing else will have it any more. images are ImageMoves, if any."""
    problem = ""
    try:
        there = read(path)
        if not force and there is not None and fingerprint(there) != known:
            why = "already exists" if known is None else "changed on disk"
            raise NotSaved(f"{path.name} {why} (:w! overwrites it)")
        # Replacing a file only takes write access to its folder, so nothing else would
        # stop this.
        if not force and there is not None and not os.access(path, os.W_OK):
            raise NotSaved(f"{path.name} is read-only (:w! overwrites it)")
        if there is not None and (there != data or asides):
            when = path.stat().st_mtime
            problem = keep(versions, there, when, original=True)
        if images:
            images.copy()
        write(path, data)
    except OSError as error:
        if images:
            images.undo()
        raise NotSaved(error.strerror) from error

    # Before the new version, so that this stays the latest one.
    left = []
    for aside in reversed(asides):  # the oldest first
        add = partial(versions.record_unwritten, aside.text.encode(), aside.base)
        done, why = _try(add, "text that was not written")
        problem = why or problem
        if not done:
            left.insert(0, aside)
    if there != data:
        problem = keep(versions, data, base=base) or problem
    if images:
        problem = images.finish() or problem
    return Saved(problem, left)


def keep(versions, data, when=None, original=False, base=None):
    """See Versions.record(). Returns what went wrong, or "". That is no reason not to
    save the note."""
    add = partial(versions.record, data, when, original, base)
    return _try(add, "this version")[1]


def _try(add, what):
    """Returns whether it is in the history now, and what went wrong, or ""."""
    try:
        try:
            add()
        except Damaged as aside:
            add()
            return True, f"its history was damaged, and is now in {aside}"
    except OSError as error:
        return False, f"{what} is not in its history, {error.strerror}"
    return True, ""
