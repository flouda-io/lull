# SPDX-License-Identifier: GPL-3.0-or-later
"""Finds a pattern in all notes of a vault, in steps, so that others get a turn too."""

from pathlib import Path
from typing import NamedTuple

from lull.files import read, walk_notes

MOST = 300  # lines. Typing on is quicker than reading more
BEFORE = 20  # letters shown before the first match in a line
MOST_SHOWN = 200  # letters of a line, more than the panel has room for


class Hit(NamedTuple):
    """A line with matches in it."""

    offset: int  # of the first match, in the note
    piece: str  # the part of the line to show
    spans: list[tuple[int, int, int]]  # where each match is in that, and in the note


class Group(NamedTuple):
    """The hits in one note."""

    note: str | None  # the id, if it is open
    path: Path | None
    hits: list[Hit]


class NotePaths:
    """The notes in a folder. Going through them again continues where the last time
    stopped looking, and None stands for a step without a note."""

    def __init__(self, root):
        self._known = []
        self._folders = walk_notes(root)

    def __iter__(self):
        place = 0
        while True:
            while place < len(self._known):
                yield self._known[place]
                place += 1
            found = next(self._folders, None)
            if found is None:
                return
            self._known += found
            yield None


def search(pattern, opened, paths):
    """Yields a Group for each note with a match, and None for any other step. opened
    gives the id, path and text of the open notes. Their files are left out."""
    left = MOST
    skip = set()
    for note, path, text in opened:
        if path:
            skip |= {path, path.resolve()}
        hits = find_hits(pattern, text, left)
        left -= len(hits)
        yield Group(note, path, hits) if hits else None
        if not left:
            return
    for path in paths:
        if path is None or path in skip:
            yield None
            continue
        try:
            text = (read(path) or b"").decode()
        except (OSError, UnicodeDecodeError):
            continue
        hits = find_hits(pattern, text, left)
        left -= len(hits)
        yield Group(None, path, hits) if hits else None
        if not left:
            return


def find_hits(pattern, text, most):
    """The lines with a match, but no more than most."""
    hits = []
    shown_from = shown_to = line_end = -1
    for match in pattern.finditer(text):
        start, end = match.span()
        if start == end:
            continue
        if start >= line_end:
            if len(hits) == most:
                break
            line_start = text.rfind("\n", 0, start) + 1
            line_end = text.find("\n", start)
            if line_end < 0:
                line_end = len(text)
            line = text[line_start:line_end]
            indent = len(line) - len(line.lstrip())
            shown_from = min(line_start + indent, start)
            dots = ""
            if start - shown_from > BEFORE:
                shown_from, dots = start - BEFORE, "…"
            shown_to = min(line_end, shown_from + MOST_SHOWN)
            piece = dots + clean(text[shown_from:shown_to].rstrip())
            hits.append(Hit(start, piece, []))
            shown_from -= len(dots)
        piece = hits[-1].piece
        first = start - shown_from
        last = min(end - shown_from, len(piece))
        if first < last:
            hits[-1].spans.append((first, last, start))
    return hits


def clean(text):
    """Without tabs and anything else that a list can't show, but just as long."""
    return "".join(char if char.isprintable() else " " for char in text)
