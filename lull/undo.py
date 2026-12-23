# SPDX-License-Identifier: GPL-3.0-or-later
"""Lets u and Ctrl+R go on through the versions of a note, once it has no single edits
left to undo or redo."""

from lull.files import fingerprint
from lull.version_tree import Aside


class Undo:
    """window has say, note and note_history."""

    def __init__(self, window):
        self._window = window
        self._before = ""  # the text before the undo or redo that is going on
        self._first = False  # is it the first undo after an edit?

    def watch(self, note):
        """Undoing can lead past a version, and what is written then belongs to another
        one. So note.base has to follow."""
        buffer = note.buffer
        for name in ("undo", "redo"):
            back = name == "undo"
            buffer.connect(name, lambda _: self._on_start(note))
            buffer.connect_after(name, lambda _, back=back: self._on_done(note, back))

    def _on_start(self, note):
        self._before = note.text
        self._first = not note.buffer.get_can_redo()

    def _on_done(self, note, back):
        if note is not self._window.note:
            return
        _, tree = self._window.note_history()
        base = _base(note, tree)
        if back and self._first:
            note.furthest = Aside(self._before, base)
        if tree.versions:
            note.base = base_after(
                tree, base, note.asides, self._before, note.text, back
            )

    def older(self):
        """For u, when there is no edit left to undo."""
        note = self._window.note
        versions, tree = self._window.note_history()
        if not tree.versions:
            return
        text = note.text
        here = find(tree, text)
        number = here.parent if here else _base(note, tree)
        version = next((one for one in tree.versions if one.number == number), None)
        if not version:
            self._window.say("there is no older version")
            return

        # Undo starts anew there, so keep what only it could bring back.
        unwritten = [] if here else [Aside(text, number)]
        if note.buffer.get_can_redo() and note.furthest:
            unwritten.append(note.furthest)
        asides = list(note.asides)
        for aside in unwritten:
            known = any(aside.text == one.text for one in asides)
            if not known and not find(tree, aside.text):
                asides.insert(0, aside)
        self._go_to(versions, version, tree, asides)

    def newer(self):
        """For Ctrl+R, when there is no edit left to redo."""
        note = self._window.note
        versions, tree = self._window.note_history()
        if not tree.versions:
            return
        here = find(tree, note.text)
        there = here and find_newer(tree, here.number, note.asides)
        if not there:
            self._window.say("there is no newer version")
        elif isinstance(there, Aside):
            asides = [one for one in note.asides if one != there]
            note.put(there.text, there.base, asides, undoable=False)
            self._window.say("not written yet")
        else:
            self._go_to(versions, there, tree, note.asides)

    def _go_to(self, versions, version, tree, asides):
        try:
            text = versions.text(version)
        except OSError as error:
            why = error.strerror
            self._window.say(f"can't show version {version.number}: {why}")
            return
        self._window.note.put(text, version.number, asides, undoable=False)
        hint = "" if version.number == tree.current else ", :w writes it"
        self._window.say(f"version {version.number}{hint}")


def _base(note, tree):
    return tree.current if note.base is None else note.base


def find(tree, text):
    """The version with this text, or None."""
    content = fingerprint(text.encode())
    return next((one for one in tree.versions if one.content == content), None)


def find_newer(tree, number, asides):
    """What comes after this version on the way to the latest one: a version, or an
    aside made from this one. Asides are newer than any version. None at the end."""
    toward = {}  # for each version after this one, the first step on the way there
    for one in tree.versions:  # parents come first
        if one.parent == number:
            toward[one.number] = one
        elif one.parent in toward:
            toward[one.number] = toward[one.parent]
    for aside in asides:
        if aside.base == number:
            return aside
        if aside.base in toward:
            return toward[aside.base]
    for one in reversed(tree.versions):
        if one.number in toward:
            return toward[one.number]
    return None


def base_after(tree, base, asides, before, after, back):
    """The number of the version that the text belongs to after an undo (back) or redo
    changed it. base is the one it belonged to before."""
    here = find(tree, after)
    if here:
        return here.number
    for aside in asides:
        if aside.text == after and aside.base is not None:
            return aside.base
    left = find(tree, before) if back else None
    if left and left.parent is not None:
        return left.parent  # these are the edits that led to it
    return base
