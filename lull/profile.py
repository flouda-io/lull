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
from contextlib import suppress
from functools import partial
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

    def known_notes(self, path):
        """The notes that something is kept of, at this path or in that folder."""
        known = [path] if self.note(path).is_dir() else []
        for place in self._mirror(path).rglob(f"{OURS}/notes/*"):
            folder = Path("/") / place.parents[2].relative_to(self._root)
            known.append(folder / place.name)
        return known

    def vaults(self):
        """The folders that were opened as a vault, the last one first."""
        return [folder for folder in self._opened() if folder.is_dir()]

    def last_vault(self):
        """The one that was opened last, or None if there is none or it is gone."""
        last = next(iter(self._opened()), None)
        return last if last and last.is_dir() else None

    def vault_around(self, folder):
        """The outermost vault that a folder is in, or else the folder itself. The home
        folder does not count, because nearly everything is in there."""
        home = Path.home().resolve()
        around = [
            vault
            for vault in self.vaults()
            if vault in folder.parents and vault not in (home, *home.parents)
        ]
        return min(around, key=lambda vault: len(vault.parts), default=folder)

    def _opened(self):
        """Also those that are gone by now."""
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
            found.append((opened, Path("/") / Path(place).relative_to(self._root)))
        return [folder for _, folder in sorted(found, reverse=True)]

    def move(self, moves):
        """Follow files and folders that were moved, given as pairs of the old and the
        new path, the deepest old ones first. Raises OSError, after putting everything
        back that it can."""
        undo = []  # what takes back each step
        try:
            self._move(moves, undo)
        except OSError:
            for step in reversed(undo):
                with suppress(OSError):  # the others may still work
                    step()
            raise

    def _move(self, moves, undo):
        def rename(old, new):
            old.rename(new)
            undo.append(partial(new.rename, old))

        def make(folder):
            for one in (*reversed(folder.parents), folder):
                if not one.exists():
                    one.mkdir(exist_ok=True)
                    undo.append(one.rmdir)  # which only takes empty ones

        waiting = self._root / f".moving-{uuid.uuid4()}"
        arriving = []
        # Everything leaves first, because names can be swapped.
        for number, (origin, target) in enumerate(moves):
            find = self._mirror if target.is_dir() else self.note
            place = None
            if find(origin).exists():
                make(waiting)
                place = waiting / str(number)
                rename(find(origin), place)
            arriving.append((find(target), place))
        for target, place in sorted(arriving, key=lambda one: len(one[0].parts)):
            if target.exists():
                # From something that was deleted. It is not about what is there now.
                old = f"{target.name[:200]}.before-{time.time_ns()}"
                rename(target, target.with_name(old))
            if place:
                make(target.parent)
                rename(place, target)
        with suppress(OSError):  # it may not exist, and an empty one does no harm
            waiting.rmdir()


def _state_folder():
    state = os.environ.get("XDG_STATE_HOME", "")
    # Only a full path counts, says the standard.
    base = Path(state) if state.startswith("/") else Path.home() / ".local/state"
    return base / "lull"
