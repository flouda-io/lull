# SPDX-License-Identifier: GPL-3.0-or-later
"""Names, reading and writing of notes."""

import os
import re
from pathlib import Path


def has_ending(name):
    """Such as "plan.md" or "photo.png", but not "version 1.2"."""
    return re.search(r"\.[A-Za-z]\w*$", name) is not None


def note_path(folder, name):
    """The file that a name such as "ideas" or "../work/plan.md" means."""
    path = (folder / Path(name).expanduser()).resolve()
    if has_ending(path.name) or path.exists():
        return path
    return path.with_name(f"{path.name}.md")


def read(path):
    """The bytes of a file, or None if there is no such file."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def write(path, data):
    """Replace a file in one step, so that a crash can't leave half a note. A link stays a
    link: the file it leads to gets replaced."""
    path = path.resolve()
    new = path.with_name(f".{path.name}.lull-new")
    try:
        with new.open("wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if path.exists():
            new.chmod(path.stat().st_mode & 0o7777)
        new.replace(path)
    finally:
        new.unlink(missing_ok=True)
