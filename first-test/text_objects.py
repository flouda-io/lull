# SPDX-License-Identifier: GPL-3.0-or-later
"""Finds what iw, a", i( and % mean in a text. Only vim.py uses this.

Everything here works on plain text and offsets, and changes nothing.
"""

import re
from typing import NamedTuple

BRACKETS = {key: pair for pair in ("()", "[]", "{}", "<>") for key in pair}
BRACKETS |= {"b": "()", "B": "{}"}
QUOTES = "\"'`"
SENTENCE = re.compile(r"\S.*?(?:[.!?][)\]\"']*(?=\s|$)|$)(\s*)", re.DOTALL)


class Found(NamedTuple):
    start: int
    end: int  # just after the last character
    linewise: bool = False


def find(text, at, around, kind):
    """The text object at an offset, or None. around is a instead of i."""
    if kind in ("w", "W"):
        return _word(text, at, around, big=kind == "W")
    if kind == "p":
        return _paragraph(text, at, around)
    if kind == "s":
        return _sentence(text, at, around)
    if kind in BRACKETS:
        pair = enclosing(text, at, BRACKETS[kind])
    elif kind in QUOTES:
        pair = quoted(text, at, kind)
    else:
        return None
    if pair is None:
        return None
    first, last = pair
    return Found(first, last + 1) if around else Found(first + 1, last)


def match(text, at):
    """Where % goes: the partner of the first bracket or quote from here on."""
    _, line_end = _line(text, at)
    for place in range(at, line_end):
        char = text[place]
        partner = None
        if char in "()[]{}":
            partner = _partner(text, place, BRACKETS[char])
        elif char in QUOTES:
            for pair in _quote_pairs(text, place, char):
                if place in pair:
                    partner = pair[0] if place == pair[1] else pair[1]
        if partner is not None:
            return partner
    return None


def enclosing(text, at, pair):
    """The offsets of the brackets around (or at) an offset."""
    if text[at : at + 1] == pair[0]:
        first = at
    else:
        depth = 0
        for first in range(min(at, len(text)) - 1, -1, -1):
            if text[first] == pair[1]:
                depth += 1
            elif text[first] == pair[0]:
                if not depth:
                    break
                depth -= 1
        else:
            return None
    last = _partner(text, first, pair)
    return None if last is None else (first, last)


def quoted(text, at, quote):
    """The offsets of the quotes around an offset, or of the next ones on the line."""
    pairs = _quote_pairs(text, at, quote)
    return next((pair for pair in pairs if pair[1] >= at), None)


def _partner(text, place, pair):
    forward = text[place] == pair[0]
    places = range(place, len(text)) if forward else range(place, -1, -1)
    depth = 0
    for other in places:
        if text[other] in pair:
            depth += 1 if text[other] == text[place] else -1
            if not depth:
                return other
    return None


def _quote_pairs(text, at, quote):
    start, end = _line(text, at)
    # The ' in don't is no quote.
    pattern = r"(?<!\w)'|'(?!\w)" if quote == "'" else re.escape(quote)
    places = [start + found.start() for found in re.finditer(pattern, text[start:end])]
    return list(zip(places[::2], places[1::2], strict=False))


def _line(text, at):
    end = text.find("\n", at)
    return text.rfind("\n", 0, at) + 1, len(text) if end < 0 else end


def _word(text, at, around, big):
    line_start, line_end = _line(text, at)
    if line_start == line_end:
        return None
    at = min(at, line_end - 1)

    def kind(place):
        char = text[place]
        if char.isspace():
            return "space"
        return "word" if big or char.isalnum() or char == "_" else "sign"

    def run_end(place):
        first = kind(place)
        while place < line_end and kind(place) == first:
            place += 1
        return place

    def run_start(place):
        first = kind(place)
        while place > line_start and kind(place - 1) == first:
            place -= 1
        return place

    start, end = run_start(at), run_end(at)
    if around and end < line_end and "space" in (kind(at), kind(end)):
        end = run_end(end)
    elif around and start > line_start and kind(start - 1) == "space":
        before = run_start(start - 1)
        if before > line_start:  # keep the indentation
            start = before
    return Found(start, end)


def _paragraph(text, at, around):
    lines = text.splitlines(keepends=True) if text else []
    starts, total = [], 0
    for line in lines:
        starts.append(total)
        total += len(line)
    if not lines:
        return None
    here = sum(start <= at for start in starts) - 1

    def blank(line):
        return not lines[line].strip()

    def run_end(line):
        first = blank(line)
        while line < len(lines) and blank(line) == first:
            line += 1
        return line

    def run_start(line):
        first = blank(line)
        while line > 0 and blank(line - 1) == first:
            line -= 1
        return line

    first, last = run_start(here), run_end(here)
    if around and last < len(lines):
        last = run_end(last)
    elif around and first > 0:
        first = run_start(first - 1)
    end = starts[last] if last < len(lines) else total
    return Found(starts[first], end, linewise=True)


def _sentence(text, at, around):
    paragraph = _paragraph(text, at, around=False)
    if paragraph is None:
        return None
    for found in SENTENCE.finditer(text, paragraph.start, paragraph.end):
        if at < found.end():
            return Found(found.start(), found.end() if around else found.start(1))
    return None
