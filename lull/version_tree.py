# SPDX-License-Identifier: GPL-3.0-or-later
"""Where the lines and dots of a tree of versions go, and how old each one is."""

import time
from typing import NamedTuple


class Aside(NamedTuple):
    """Text that was never written, kept while another version is in the note."""

    text: str
    base: int | None  # the number of the version it was made from


class Lanes(NamedTuple):
    """What to draw beside one row. Lanes are counted from the left."""

    lane: int  # where its dot is
    passing: list[int]  # lines that go straight through
    joining: list[int]  # lines from above that end in the dot
    goes_on: bool  # is there a line from the dot to the rows below?


def lay_out(nodes):
    """nodes are pairs of a key and that of its parent, the latest one first. A parent
    that is not there is like none."""
    keys = {key for key, _ in nodes}
    waiting = []  # for each lane, the parent it leads to, or None
    rows = []
    for key, parent in nodes:
        joining = [i for i, one in enumerate(waiting) if one == key]
        passing = [i for i, one in enumerate(waiting) if one is not None and one != key]
        if joining:
            lane = joining[0]
        elif None in waiting:
            lane = waiting.index(None)
        else:
            lane = len(waiting)
            waiting.append(None)
        for i in joining:
            waiting[i] = None
        goes_on = parent is not None and parent in keys
        waiting[lane] = parent if goes_on else None
        rows.append(Lanes(lane, passing, joining, goes_on))
        while waiting and waiting[-1] is None:
            waiting.pop()
    return rows


def age(when, now):
    """Such as "4 min ago", or the date once it is a day old."""
    seconds = now - when
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    then, today = time.localtime(when), time.localtime(now)
    year = "" if then.tm_year == today.tm_year else " %Y"
    return f"{then.tm_mday} " + time.strftime(f"%b{year}, %H:%M", then)
