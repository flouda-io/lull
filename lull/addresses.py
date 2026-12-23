# SPDX-License-Identifier: GPL-3.0-or-later
"""Finds website addresses that are written as they are, without []() or <>. Where one
starts and ends is about the same as on GitHub."""

import re

_ADDRESS = re.compile(rb"(https?://|www\.)[^\s<]+", re.IGNORECASE)
_BEFORE = b" \t*_~(["  # what can stand right before one
_NOT_LAST = b"?!.,:;*_~'\""  # these belong to the sentence around it
_BRACKETS = {b")": b"(", b"]": b"["}


def find_addresses(line, first, last):
    """Where they start and end in this part of a line. All of it is in bytes."""
    found = []
    for match in _ADDRESS.finditer(line, first, last):
        start = match.start()
        if start > first and line[start - 1] not in _BEFORE:
            continue
        address = _trimmed(match[0])
        if len(address) > len(match[1]):
            found.append((start, start + len(address)))
    return found


def _trimmed(address):
    while True:
        shorter = address.rstrip(_NOT_LAST)
        closing = shorter[-1:]
        # (see https://example.net/a_(b)) keeps only the first bracket.
        opening = _BRACKETS.get(closing)
        if opening and shorter.count(closing) > shorter.count(opening):
            shorter = shorter[:-1]
        if shorter == address:
            return address
        address = shorter
