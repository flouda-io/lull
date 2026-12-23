# SPDX-License-Identifier: GPL-3.0-or-later
"""Where a vault's session is kept between two runs of Lull: ~/.local/state/lull has a
folder for each vault, with session.json and a plain file for each unsaved text."""

import fcntl
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import NamedTuple

from lull.files import read, write

VERSION = 1  # of what session.json looks like


class InUse(Exception):
    """Another window has this session."""


class Broken(Exception):
    """session.json makes no sense. It was put aside, under the name in the message."""


class StoredNote(NamedTuple):
    id: str
    path: Path | None
    cursor: int
    mode: str
    on_disk: str | None  # the fingerprint of the file its text started from
    unsaved: bool  # is there a text for it?


class StoredFiles(NamedTuple):
    """The Files tab."""

    folders: list[Path]  # the open ones
    place: Path | None  # what the cursor was on


class StoredSearch(NamedTuple):
    """The Search tab. The list itself is made again."""

    typed: str
    note: str | None  # these three are for the row the cursor was on
    path: Path | None
    offset: int | None


class StoredPanel(NamedTuple):
    visible: bool
    tab: str  # its name
    files: StoredFiles | None
    search: StoredSearch | None = None


class StoredTyped(NamedTuple):
    """Earlier ":" commands and searches, the latest one last."""

    commands: list[str]
    searches: list[str]


class Stored(NamedTuple):
    notes: list[StoredNote]
    settings: dict[str, int]
    panel: StoredPanel | None
    typed: StoredTyped | None = None


class SessionFiles:
    """Raises InUse or OSError if this window can't have the session. Otherwise nobody
    else can, until close() or until this process ends, however it ends."""

    def __init__(self, folder, state=None):
        """state is the folder for all sessions."""
        state = state or _state_folder()
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        # The name is for people. The number tells apart folders with the same name.
        name = re.sub(r"[^\w.-]", "_", folder.name)[:60]
        number = hashlib.sha256(os.fsencode(folder)).hexdigest()[:16]
        self.place = state / f"{name}-{number}"
        self.place.mkdir(mode=0o700, exist_ok=True)
        self._folder = folder
        self._json = self.place / "session.json"
        self._written = {}  # the text in each file, by the note's id
        self._last = None  # what is in session.json
        self._lock = (self.place / "lock").open("w")
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.close()
            raise InUse from None
        except OSError:
            self.close()
            raise
        os.utime(self._lock.fileno())  # for known_vaults()

    def close(self):
        self._lock.close()

    def load(self):
        """What was stored, or None if there is no session yet."""
        data = read(self._json)
        if data is None:
            return None
        try:
            found = json.loads(data)
            if found["version"] != VERSION:
                raise ValueError("from another version of Lull")
            notes = [_stored_note(one) for one in found["notes"]]
            settings = dict(found["settings"])
            if not all(isinstance(value, int) for value in settings.values()):
                raise ValueError("a setting is not a number")
            panel = _stored_panel(found.get("panel"))
            typed = _stored_typed(found.get("typed"))
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            aside = self._json.with_name(f"broken-{time.time_ns()}.json")
            self._json.rename(aside)
            raise Broken(str(aside)) from error
        self._last = data
        return Stored(notes, settings, panel, typed)

    def text(self, note_id):
        """The unsaved text of a note. Raises OSError or UnicodeDecodeError."""
        text = self._text_file(note_id).read_bytes().decode()
        self._written[note_id] = text
        return text

    def store(self, stored, texts):
        """texts has the unsaved ones, by the note's id. In this order, a crash halfway
        leaves no note without its text."""
        for note_id, text in texts.items():
            if self._written.get(note_id) != text:
                write(self._text_file(note_id), text.encode())
                self._written[note_id] = text
        everything = {
            "version": VERSION,
            "folder": str(self._folder),
            "settings": stored.settings,
            "panel": stored.panel and _panel_to_store(stored.panel),
            "typed": stored.typed and stored.typed._asdict(),
            "notes": [
                {**note._asdict(), "path": str(note.path) if note.path else None}
                for note in stored.notes
            ],
        }
        data = json.dumps(everything, indent=2).encode()
        if data != self._last:
            write(self._json, data)
            self._last = data
        # Only texts we know. Others may be all that is left of a broken session.
        for note_id in self._written.keys() - texts.keys():
            self._text_file(note_id).unlink(missing_ok=True)
            del self._written[note_id]

    def _text_file(self, note_id):
        return self.place / f"{note_id}.md"


def known_vaults(state=None):
    """The folders that have a session, the one opened last first."""
    found = []
    for stored in (state or _state_folder()).glob("*/session.json"):
        try:
            opened = (stored.parent / "lock").stat().st_mtime_ns
            folder = Path(json.loads(stored.read_bytes())["folder"])
        except (OSError, ValueError, TypeError, KeyError):
            continue  # no use to anyone who is looking for a vault
        if folder.is_dir():
            found.append((opened, folder))
    return [folder for _, folder in sorted(found, reverse=True)]


def _state_folder():
    state = os.environ.get("XDG_STATE_HOME", "")
    # Only a full path counts, says the standard.
    base = Path(state) if state.startswith("/") else Path.home() / ".local/state"
    return base / "lull"


def _stored_note(found):
    note = StoredNote(**found)
    if not isinstance(note.cursor, int) or note.cursor < 0:
        raise ValueError("not a place in the text")
    if note.mode not in ("live", "read-only", "source"):
        raise ValueError("no such viewing mode")
    # The id becomes a file name, so it must be nothing else than an id.
    path = Path(note.path) if note.path is not None else None
    return note._replace(id=str(uuid.UUID(note.id)), path=path)


def _panel_to_store(panel):
    files = panel.files and {
        "folders": [str(path) for path in panel.files.folders],
        "place": str(panel.files.place) if panel.files.place else None,
    }
    search = panel.search and {
        **panel.search._asdict(),
        "path": str(panel.search.path) if panel.search.path else None,
    }
    return {**panel._asdict(), "files": files, "search": search}


def _stored_panel(found):
    if not found:
        return None
    panel = StoredPanel(**found)
    files = search = None
    if panel.files:
        files = StoredFiles(**panel.files)
        folders = [Path(name) for name in files.folders]
        place = Path(files.place) if files.place else None
        files = StoredFiles(folders, place)
    if panel.search:
        search = StoredSearch(**panel.search)
        if not isinstance(search.typed, str):
            raise ValueError("not a search")
        if not isinstance(search.offset, int | None):
            raise ValueError("not a place in the text")
        search = search._replace(path=Path(search.path) if search.path else None)
    return panel._replace(files=files, search=search)


def _stored_typed(found):
    if not found:
        return None
    typed = StoredTyped(**found)
    for texts in typed:
        if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
            raise ValueError("not a list of texts")
    return typed
