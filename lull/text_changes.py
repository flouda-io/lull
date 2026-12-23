# SPDX-License-Identifier: GPL-3.0-or-later
"""What differs between two versions of a text. Changing only that keeps the cursor and
the scroll position where they were."""

from difflib import SequenceMatcher

MOST_COMPARED = 2000  # lines, or it could take noticeably long


def find_changes(old, new):
    """The pieces of old to replace, first one first: start, end and the new text."""
    before, after = old.splitlines(keepends=True), new.splitlines(keepends=True)
    shorter = min(len(before), len(after))
    top = 0
    while top < shorter and before[top] == after[top]:
        top += 1
    bottom = 0
    while bottom < shorter - top and before[-1 - bottom] == after[-1 - bottom]:
        bottom += 1
    start = sum(map(len, before[:top]))
    before = before[top : len(before) - bottom]
    after = after[top : len(after) - bottom]
    if max(len(before), len(after)) > MOST_COMPARED:
        return [(start, start + sum(map(len, before)), "".join(after))]

    starts = [start]  # of each line that is left, and the end of the last one
    for line in before:
        starts.append(starts[-1] + len(line))
    steps = SequenceMatcher(None, before, after).get_opcodes()
    return [
        (starts[first], starts[last], "".join(after[new_first:new_last]))
        for kind, first, last, new_first, new_last in steps
        if kind != "equal"
    ]


def moved(offset, changes):
    """Where a place in the old text is in the new one."""
    shift = 0
    for start, end, text in changes:
        if offset < start:
            break
        if offset < end:
            return start + shift + min(offset - start, len(text))
        shift += len(text) - (end - start)
    return offset + shift
