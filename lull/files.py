# SPDX-License-Identifier: GPL-3.0-or-later
"""Names, reading and writing of notes."""

import hashlib
import os
import re
import uuid
from contextlib import suppress
from pathlib import Path
from urllib.parse import quote

MOST_SEARCHED = 20000  # files, to stay quick when the folder is huge


def has_ending(name):
    """Such as "plan.md" or "photo.png", but not "version 1.2"."""
    return re.search(r"\.[A-Za-z]\w*$", name) is not None


def note_path(folder, name):
    """The file that a name such as "ideas" or "../work/plan.md" means. Links in it stay:
    a link in a vault belongs to that vault."""
    path = Path(os.path.abspath(folder / Path(name).expanduser()))
    if has_ending(path.name) or path.exists():
        return path
    return path.with_name(f"{path.name}.md")


def quoted(name):
    """As the address in a link: without spaces or brackets. Other letters stay easy to
    read."""
    return re.sub(r"[\s()<>%#\\:]", lambda sign: quote(sign[0]), name)


def read(path):
    """The bytes of a file, or None if there is no such file."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def as_text(data):
    """Raises UnicodeDecodeError if it is not text. That includes a NUL byte: it is valid
    UTF-8, but GTK takes it for the end of the text, and the rest would get lost."""
    nul = data.find(b"\0")
    if nul >= 0:
        raise UnicodeDecodeError("utf-8", data, nul, nul + 1, "NUL byte")
    return data.decode()


def write(path, data):
    """Replace a file in one step, so that a crash can't leave half a note. A link stays a
    link: the file it leads to gets replaced."""
    path = path.resolve()
    # A name of its own, because another window could write the same file. Without the
    # note's name, which may be as long as names can get.
    new = path.with_name(f".lull-{uuid.uuid4()}")
    try:
        with new.open("xb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        with suppress(FileNotFoundError):  # then there are no permissions to keep
            new.chmod(path.stat().st_mode & 0o7777)
        new.replace(path)
    finally:
        new.unlink(missing_ok=True)


def find_notes(root):
    """Every note in a folder and the ones inside it, but no hidden ones."""
    return [path for found in walk_notes(root) for path in found]


def walk_notes(root):
    """The same, as a list for each folder."""
    seen = 0
    for place, folders, names in os.walk(root):
        folders[:] = sorted(name for name in folders if not name.startswith("."))
        seen += len(folders) + len(names)
        yield [
            Path(place, name)
            for name in sorted(names, key=str.lower)
            if name.endswith(".md") and not name.startswith(".")
        ]
        if seen > MOST_SEARCHED:
            break


def fingerprint(data):
    """Tells if a file still has the content it had. None is for no file."""
    return None if data is None else hashlib.sha256(data).hexdigest()


def short(path):
    """With ~ for the home folder."""
    home = Path.home()
    if path == home:
        return "~"
    return f"~/{path.relative_to(home)}" if home in path.parents else str(path)
