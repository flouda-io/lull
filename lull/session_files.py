# SPDX-License-Identifier: GPL-3.0-or-later
"""How a vault and the unsaved text of a note look on disk. profile.py knows where."""

import fcntl
import json
import os
import time
import uuid
from pathlib import Path
from typing import NamedTuple

from lull.edited import Edited
from lull.files import read, write
from lull.version_tree import Aside

VERSION = 1  # of what vault.json looks like


class InUse(Exception):
    """Another window has this."""


class Broken(Exception):
    """vault.json makes no sense. It was put aside, under the name in the message."""


class StoredNote(NamedTuple):
    """An open note. Its text is stored apart from this."""

    id: str
    path: Path | None
    cursor: int
    mode: str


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
    edited: list[Edited] = ()  # the latest one first


class Unsaved(NamedTuple):
    """The unsaved text of a note with a name."""

    text: str
    on_disk: str | None  # the fingerprint of the file it was started from
    base: int | None = None  # the version it was made from, if not the current one
    asides: list[Aside] = ()


class _Owned:
    """A place that belongs to one window, until close() or until this process ends,
    however it ends. Raises InUse or OSError if this window can't have it."""

    def __init__(self, place):
        self.place = place
        place.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._lock = (place / "lock").open("w")
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.close()
            raise InUse from None
        except OSError:
            self.close()
            raise

    def close(self):
        self._lock.close()


class NoteFiles(_Owned):
    """The unsaved text of a note with a name."""

    def __init__(self, place):
        super().__init__(place)
        self._last = None  # what is stored

    @staticmethod
    def has_text(place):
        return _text_file(place).exists()

    def load(self):
        """The Unsaved, or None if there is no text. Raises OSError or
        UnicodeDecodeError."""
        data = read(_text_file(self.place))
        if data is None:
            return None
        text = data.decode()
        try:
            found = json.loads(read(self._about) or b"{}")
            asides = [Aside(*one) for one in found.get("asides", ())]
            self._last = Unsaved(text, found["on_disk"], found.get("base"), asides)
        except (ValueError, TypeError, KeyError, AttributeError):
            # Then Lull says that the file changed, to be safe.
            self._last = Unsaved(text, None, None, [])
        return self._last

    def store(self, unsaved):
        text, *about = unsaved
        old_text, *old_about = self._last or (None,)
        # The asides first. They may have the text that is about to be replaced.
        if about != old_about:
            data = dict(zip(("on_disk", "base", "asides"), about, strict=True))
            write(self._about, json.dumps(data).encode())
        if text != old_text:
            write(_text_file(self.place), text.encode())
        self._last = unsaved

    def clear(self):
        _text_file(self.place).unlink(missing_ok=True)
        self._about.unlink(missing_ok=True)
        self._last = None

    def put_aside(self):
        """Make room for another text. Returns where the old one is now."""
        aside = self.place / f"unsaved-{time.time_ns()}.md"
        if self._about.exists():
            self._about.rename(aside.with_suffix(".json"))
        _text_file(self.place).rename(aside)
        self._last = None
        return aside

    @property
    def _about(self):
        return self.place / "unsaved.json"


def _text_file(place):
    return place / "unsaved.md"


class VaultFiles(_Owned):
    """The session of a vault, and its notes without a name. Paths in the vault are
    stored without the vault's own, so that it can be moved."""

    def __init__(self, place, folder):
        super().__init__(place)
        self._folder = folder
        self._json = place / "vault.json"
        self._nameless = place / "unnamed"
        self._written = {}  # the text in each file there, by the note's id
        self._last = None  # what is in vault.json
        os.utime(self._lock.fileno())  # for Profile.vaults()

    def load(self):
        """What was stored, or None if there is no session yet."""
        data = read(self._json)
        if data is None:
            return None
        try:
            found = json.loads(data)
            if found["version"] != VERSION:
                raise ValueError("from another version of Lull")
            notes = [self._stored_note(one) for one in found["notes"]]
            settings = dict(found["settings"])
            if not all(isinstance(value, int) for value in settings.values()):
                raise ValueError("a setting is not a number")
            panel = self._stored_panel(found.get("panel"))
            typed = _stored_typed(found.get("typed"))
            edited = [self._stored_edited(one) for one in found.get("edited", ())]
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            aside = self._json.with_name(f"broken-{time.time_ns()}.json")
            self._json.rename(aside)
            raise Broken(str(aside)) from error
        self._last = data
        return Stored(notes, settings, panel, typed, edited)

    def text(self, note_id):
        """The text of a note without a name. Raises OSError or UnicodeDecodeError."""
        text = self._nameless_file(note_id).read_bytes().decode()
        self._written[note_id] = text
        return text

    def store(self, stored, texts):
        """texts has those of the notes without a name, by their id. In this order, a
        crash halfway leaves no note without its text."""
        if texts:
            self._nameless.mkdir(exist_ok=True)
        for note_id, text in texts.items():
            if self._written.get(note_id) != text:
                write(self._nameless_file(note_id), text.encode())
                self._written[note_id] = text
        everything = {
            "version": VERSION,
            "settings": stored.settings,
            "panel": stored.panel and self._panel_to_store(stored.panel),
            "typed": stored.typed and stored.typed._asdict(),
            "edited": [
                {"note": one.note, "path": self._path_to_store(one.path)}
                for one in stored.edited
            ],
            "notes": [
                {**note._asdict(), "path": self._path_to_store(note.path)}
                for note in stored.notes
            ],
        }
        data = json.dumps(everything, indent=2).encode()
        if data != self._last:
            write(self._json, data)
            self._last = data
        # Only texts we know. Others may be all that is left of a broken session.
        for note_id in self._written.keys() - texts.keys():
            self._nameless_file(note_id).unlink(missing_ok=True)
            del self._written[note_id]

    def _nameless_file(self, note_id):
        return self._nameless / f"{note_id}.md"

    def _path_to_store(self, path):
        if path is None:
            return None
        inside = path.is_relative_to(self._folder)
        return str(path.relative_to(self._folder) if inside else path)

    def _stored_path(self, found):
        # A full path stays as it is here.
        return None if found is None else self._folder / found

    def _stored_note(self, found):
        note = StoredNote(**found)
        if not isinstance(note.cursor, int) or note.cursor < 0:
            raise ValueError("not a place in the text")
        if note.mode not in ("live", "read-only", "source"):
            raise ValueError("no such viewing mode")
        # The id becomes a file name, so it must be nothing else than an id.
        note_id = str(uuid.UUID(note.id))
        return note._replace(id=note_id, path=self._stored_path(note.path))

    def _stored_edited(self, found):
        entry = Edited(**found)
        if (entry.note is None) == (entry.path is None):
            raise ValueError("not a note")
        return entry._replace(path=self._stored_path(entry.path))

    def _panel_to_store(self, panel):
        files = panel.files and {
            "folders": [self._path_to_store(path) for path in panel.files.folders],
            "place": self._path_to_store(panel.files.place),
        }
        search = panel.search and {
            **panel.search._asdict(),
            "path": self._path_to_store(panel.search.path),
        }
        return {**panel._asdict(), "files": files, "search": search}

    def _stored_panel(self, found):
        if not found:
            return None
        panel = StoredPanel(**found)
        files = search = None
        if panel.files:
            files = StoredFiles(**panel.files)
            folders = [self._folder / name for name in files.folders]
            files = StoredFiles(folders, self._stored_path(files.place))
        if panel.search:
            search = StoredSearch(**panel.search)
            if not isinstance(search.typed, str):
                raise ValueError("not a search")
            if not isinstance(search.offset, int | None):
                raise ValueError("not a place in the text")
            search = search._replace(path=self._stored_path(search.path))
        return panel._replace(files=files, search=search)


def _stored_typed(found):
    if not found:
        return None
    typed = StoredTyped(**found)
    for texts in typed:
        if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
            raise ValueError("not a list of texts")
    return typed
