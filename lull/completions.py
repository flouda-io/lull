# SPDX-License-Identifier: GPL-3.0-or-later
"""What the ":" line suggests: Lull's commands, and paths after :e and :w."""

import os
import re
from pathlib import Path

from lull.files import note_path
from lull.suggestions import ROWS, Suggestion, best

COMMANDS = (
    Suggestion("w", "w", "save"),
    Suggestion("w name", "w ", "save under a name", goes_on=True),
    Suggestion("w!", "w!", "save, whatever is on disk"),
    Suggestion("wa", "wa", "save all notes"),
    Suggestion("wq", "wq", "save and close Lull"),
    Suggestion("wqa", "wqa", "save all notes and close Lull"),
    Suggestion("q", "q", "close Lull"),
    Suggestion("q!", "q!", "close Lull and drop changes here"),
    Suggestion("qa!", "qa!", "close Lull and drop all changes"),
    Suggestion("bd", "bd", "close this note"),
    Suggestion("bd!", "bd!", "close it and drop changes"),
    Suggestion("new", "new", "start an empty note"),
    Suggestion("e", "e", "read again from disk"),
    Suggestion("e name", "e ", "open or start a note", goes_on=True),
    Suggestion("e!", "e!", "read again and drop changes"),
    Suggestion("live", "live", "source on the cursor's line"),
    Suggestion("read-only", "read-only", "never the source"),
    Suggestion("source", "source", "only the source"),
    Suggestion("dim", "dim", "show the syntax"),
    Suggestion("hide", "hide", "hide the syntax"),
    Suggestion("noh", "noh", "clear the search highlights"),
    Suggestion("retab", "retab", "turn tabs into spaces"),
    Suggestion("width number", "width ", "characters per line", goes_on=True),
)
WITH_PATH = re.compile(r"(e!?|new|w!?|wq|x) +(.*)")


def complete(typed, folder):
    """The suggestions for a ":" line, without its colon."""
    with_path = WITH_PATH.fullmatch(typed)
    if not with_path:
        return best(COMMANDS, typed, anywhere=False)
    try:
        return _paths(with_path[1], with_path[2], folder)
    except (OSError, RuntimeError):  # no such folder, or no such ~user
        return []


def _paths(command, name, folder):
    """Folders, and notes too when opening one. The name as typed is always there as
    well, or there would be no way to use a new one."""
    last = name.rpartition("/")[2]
    inside = name[: len(name) - len(last)]  # the folders typed so far
    opening = command.startswith(("e", "new"))
    options = []
    with os.scandir(folder / Path(inside).expanduser()) as entries:
        for entry in sorted(entries, key=lambda entry: entry.name.lower()):
            if entry.name.startswith(".") and not last.startswith("."):
                continue
            text = f"{command} {inside}{entry.name}"
            if entry.is_dir():
                options.append(Suggestion(f"{entry.name}/", f"{text}/", goes_on=True))
            elif opening and entry.name.endswith(".md"):
                options.append(Suggestion(entry.name, text))
    options = best(
        options, last, lambda one: (one.label, re.sub(r"(\.md|/)$", "", one.label))
    )

    target = note_path(folder, name)
    if not last or target.is_dir() or (opening and target.exists()):
        return options
    detail = "new note"
    if target.exists():
        detail = "overwrites it" if command.endswith("!") else "already exists"
    as_typed = Suggestion(target.name, f"{command} {name}", detail)
    # When opening, it is the last one in sight before any scrolling.
    place = ROWS - 1 if opening else 0
    return [*options[:place], as_typed, *options[place:]]
