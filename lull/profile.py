# SPDX-License-Identifier: GPL-3.0-or-later
"""Where Lull keeps what it knows about folders and notes. Nothing of it goes into the
folders themselves.

~/.local/state/lull has a folder for each profile, and that mirrors the real folders,
from / on. What is known about ~/notes is in home/you/notes/.lull in there: the vault's
own things if it was opened as one, and notes/plan.md/ for the note plan.md. So a note
has one place, whichever vault it is opened from."""

import os
import re
import time
import uuid
from pathlib import Path

DEFAULT = "default"
OURS = ".lull"  # in each mirrored folder, apart from the folders in it


def usable_name(name):
    """Can this be the name of a profile? It becomes the name of a folder."""
    return re.fullmatch(r"\w[\w.-]{0,99}", name) is not None


class Profile:
    def __init__(self, name=DEFAULT, state=None):
        """state is the folder for all profiles."""
        state = state or _state_folder()
        self.name = name
        self._root = state / name
        self.is_new = not self._root.exists()
        try:
            for folder in (state, self._root):
                folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError:
            pass  # storing something will fail too, and say so

    def _mirror(self, folder):
        return self._root / folder.relative_to(folder.anchor)

    def vault(self, folder):
        """The place for what belongs to a vault."""
        return self._mirror(folder) / OURS

    def note(self, path):
        """The place for what belongs to a note with a name."""
        return self._mirror(path.parent) / OURS / "notes" / path.name

    def vaults(self):
        """The folders that were opened as a vault, the last one first."""
        found = []
        for place, folders, _ in os.walk(self._root):
            if OURS not in folders:
                continue
            folders.remove(OURS)
            try:
                (Path(place) / OURS / "vault.json").stat()
                opened = (Path(place) / OURS / "lock").stat().st_mtime_ns
            except OSError:
                continue  # only notes are known there
            folder = Path("/") / Path(place).relative_to(self._root)
            if folder.is_dir():
                found.append((opened, folder))
        return [folder for _, folder in sorted(found, reverse=True)]

    def move(self, moves):
        """Follow files and folders that were moved, given as pairs of the old and the
        new path, the deepest old ones first. Raises OSError."""
        waiting = self._root / f".moving-{uuid.uuid4()}"
        arriving = []
        # Everything leaves first, because names can be swapped.
        for number, (origin, target) in enumerate(moves):
            find = self._mirror if target.is_dir() else self.note
            place = None
            if find(origin).exists():
                waiting.mkdir(exist_ok=True)
                place = find(origin).rename(waiting / str(number))
            arriving.append((find(target), place))
        for target, place in sorted(arriving, key=lambda one: len(one[0].parts)):
            if target.exists():
                # From something that was deleted. It is not about what is there now.
                old = f"{target.name[:200]}.before-{time.time_ns()}"
                target.rename(target.with_name(old))
            if place:
                target.parent.mkdir(parents=True, exist_ok=True)
                place.rename(target)
        if waiting.exists():
            waiting.rmdir()


def _state_folder():
    state = os.environ.get("XDG_STATE_HOME", "")
    # Only a full path counts, says the standard.
    base = Path(state) if state.startswith("/") else Path.home() / ".local/state"
    return base / "lull"
