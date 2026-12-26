# SPDX-License-Identifier: GPL-3.0-or-later
"""Notices when another program changes the file of an open note."""

from gi.repository import Gio, GLib

from lull.files import as_text, fingerprint, read

QUIET = 300  # milliseconds without a change, so that the other program is done


class DiskWatch:
    """window has open_notes, ready, keep_version and say."""

    def __init__(self, window):
        self._window = window
        self._monitors = {}  # by the path of the note
        self._stamps = {}  # what each file looked like from outside, by the note's id
        self._timer = 0
        self._waiting = False  # did check() come at a bad time?

    def follow_notes(self):
        """Call this when notes were opened, closed, named or moved."""
        paths = {note.path for note in self._window.open_notes if note.path}
        for path in self._monitors.keys() - paths:
            monitor = self._monitors.pop(path)
            if monitor:
                monitor.cancel()
        for path in paths - self._monitors.keys():
            self._monitors[path] = self._monitor(path)
        ids = {note.id for note in self._window.open_notes}
        self._stamps = {i: stamp for i, stamp in self._stamps.items() if i in ids}

    def _monitor(self, path):
        try:
            file = Gio.File.new_for_path(str(path.resolve()))
            monitor = file.monitor_file(Gio.FileMonitorFlags.NONE, None)
        except (GLib.Error, OSError):
            return None  # check() still runs when the window gets the keyboard
        monitor.connect("changed", lambda *_: self._soon())
        return monitor

    def _soon(self):
        if self._timer:
            GLib.source_remove(self._timer)
        self._timer = GLib.timeout_add(QUIET, self._on_time)

    def _on_time(self):
        self._timer = 0
        self.check()
        return GLib.SOURCE_REMOVE

    def try_again(self):
        """The bottom line changed, so vim may be done with what check() waited for."""
        if self._waiting:
            self._waiting = False
            self._soon()

    def check(self):
        """Look at the files of all open notes. Not while something is being typed: a
        message would be gone with the next key, and new text would confuse vim."""
        if not self._window.ready:
            self._waiting = True
            return
        problems = {}  # the names of the notes that have each
        for note in self._window.open_notes:
            problem = self._check_note(note) if note.path else None
            if problem:
                problems.setdefault(problem, []).append(note.path.name)
        if problems:
            self._window.say(
                "; ".join(f"{', '.join(who)}: {what}" for what, who in problems.items())
            )

    def _check_note(self, note):
        """Returns what there is to say about it, once for each change."""
        try:
            stamp = _stamp(note.path)
            if self._stamps.get(note.id) == stamp:
                return None
            data = read(note.path)
        except OSError:
            return None  # it can't be read now, which says nothing about its content
        now = fingerprint(data)
        told, note.seen = now == note.seen, now
        if now != note.on_disk and data is not None:
            if data == note.text.encode():
                note.saved(data)
            elif note.modified:
                # Without a stamp, because undoing the changes makes room for it.
                if told:
                    return None
                return "changed on disk (:w! keeps your text, :e! takes the file)"
            else:
                old = note.text.encode() if note.on_disk else None
                try:
                    note.take(as_text(data), data)
                except UnicodeDecodeError:
                    note.set_apart()
                    return "not a text file any more, your text is still here"
                before = self._stamps.get(note.id, stamp)
                self._stamps[note.id] = stamp
                return self._keep_versions(note.path, (old, before), (data, stamp))
        self._stamps[note.id] = stamp
        if now != note.on_disk and data is None and not told:
            note.set_apart()
            return "the file is gone, your text is still here (:w creates it again)"
        if now == note.on_disk and data is not None and data == note.text.encode():
            note.saved(data)  # it is back after it was gone
        return None

    def _keep_versions(self, path, old, new):
        """Both are the content and the stamp of the file. Without a history, it starts
        with the old one. Returns what went wrong, or None."""
        problem = ""
        for data, stamp in (old, new):
            if data is not None:
                when = stamp[1] and stamp[1] / 1e9
                keep = self._window.keep_version
                problem = keep(path, data, when, original=data is old[0]) or problem
        return problem or None


def _stamp(path):
    try:
        found = path.stat()
    except FileNotFoundError:
        return path, None
    return path, found.st_mtime_ns, found.st_size, found.st_ino
