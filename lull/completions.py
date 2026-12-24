# SPDX-License-Identifier: GPL-3.0-or-later
"""What the ":" line suggests: Lull's commands, paths after :e and :w,
folders after :vault, and templates after :template."""

import os
import re
from pathlib import Path

from lull.files import note_path, short
from lull.suggestions import ROWS, Suggestion, best
from lull.templates import template_names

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
    Suggestion("vault folder", "vault ", "go to another folder", goes_on=True),
    Suggestion("vault", "vault", "show which folder this is"),
    Suggestion("e", "e", "read again from disk"),
    Suggestion("e name", "e ", "open or start a note", goes_on=True),
    Suggestion("e!", "e!", "read again and drop changes"),
    Suggestion(
        "template name", "template ", "put a template in this note", goes_on=True
    ),
    Suggestion("help", "help", "how Lull works, in a new note"),
    Suggestion("live", "live", "source on the cursor's line"),
    Suggestion("read-only", "read-only", "never the source"),
    Suggestion("source", "source", "only the source"),
    Suggestion("dim", "dim", "show the syntax"),
    Suggestion("hide", "hide", "hide the syntax"),
    Suggestion("noh", "noh", "clear the search highlights"),
    Suggestion("retab", "retab", "turn tabs into spaces"),
    Suggestion("clear-history", "clear-history", "delete old versions, after asking"),
    Suggestion("width number", "width ", "characters per line", goes_on=True),
)
WITH_PATH = re.compile(r"(e!?|new|w!?|wq|x) +(.*)")
WITH_VAULT = re.compile(r"vault +(.*)")
WITH_TEMPLATE = re.compile(r"template +(.*)")


def complete(typed, folder, known_vaults):
    """The suggestions for a ":" line, without its colon. known_vaults() returns the
    folders that were opened before."""
    with_template = WITH_TEMPLATE.fullmatch(typed)
    if with_template:
        names = template_names(folder)
        options = [Suggestion(name, f"template {name}") for name in names]
        return best(options, with_template[1], lambda one: (one.label,))
    with_path = WITH_PATH.fullmatch(typed)
    with_vault = WITH_VAULT.fullmatch(typed)
    if not with_path and not with_vault:
        return best(COMMANDS, typed, anywhere=False)
    try:
        if with_vault:
            return _vaults(with_vault[1], folder, known_vaults())
        return _paths(with_path[1], with_path[2], folder)
    except (OSError, RuntimeError):  # no such folder, or no such ~user
        return []


def _paths(command, name, folder):
    """Folders, and notes too when opening one. The name as typed is always there as
    well, or there would be no way to use a new one."""
    opening = command.startswith(("e", "new"))
    options = _inside(command, name, folder, with_notes=opening)
    target = note_path(folder, name)
    if not name.rpartition("/")[2] or target.is_dir() or (opening and target.exists()):
        return options
    detail = "new note"
    if target.exists():
        detail = "overwrites it" if command.endswith("!") else "already exists"
    as_typed = Suggestion(target.name, f"{command} {name}", detail)
    # When opening, it is the last one in sight before any scrolling.
    place = ROWS - 1 if opening else 0
    return [*options[:place], as_typed, *options[place:]]


def _inside(command, name, folder, with_notes):
    """The folders that go on what was typed, and the notes there."""
    last = name.rpartition("/")[2]
    inside = name[: len(name) - len(last)]  # the folders typed so far
    options = []
    with os.scandir(folder / Path(inside).expanduser()) as entries:
        for entry in sorted(entries, key=lambda entry: entry.name.lower()):
            if entry.name.startswith(".") and not last.startswith("."):
                continue
            text = f"{command} {inside}{entry.name}"
            if entry.is_dir():
                options.append(Suggestion(f"{entry.name}/", f"{text}/", goes_on=True))
            elif with_notes and entry.name.endswith(".md"):
                options.append(Suggestion(entry.name, text))
    return best(
        options, last, lambda one: (one.label, re.sub(r"(\.md|/)$", "", one.label))
    )


def _vaults(name, folder, vaults):
    """Earlier ones, the last one first. A path also gets the folders it can go on to."""
    known = [
        Suggestion(
            vault.name or str(vault),
            f"vault {short(vault)}",
            short(vault.parent),
            names=(str(vault), short(vault)),
        )
        for vault in vaults
        if vault != folder
    ]
    options = best(known, name)
    if not name.startswith(("/", "~", ".")) and "/" not in name:
        return options
    target = (folder / Path(name).expanduser()).resolve()
    if target.is_dir() and target != folder:
        # Enter goes to a folder that was typed in full.
        options = [one for one in options if one.text != f"vault {short(target)}"]
        as_typed = Suggestion(target.name or "/", f"vault {name}", "go there")
        options.insert(0, as_typed)
    if name == "~":
        return options  # what is in it comes after ~/
    try:
        return options + _inside("vault", name, folder, with_notes=False)
    except OSError:
        return options
