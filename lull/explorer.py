# SPDX-License-Identifier: GPL-3.0-or-later
"""The panel's list of files. It is text that vim edits, and :w makes the folder look
like it."""

import os
from functools import partial
from pathlib import Path

from gi.repository import Gdk, Gio, GLib

from lull.broken_links import describe, find_broken
from lull.file_changes import INDENT, Problem, apply, find_changes
from lull.files import MOST_SEARCHED
from lull.image_moves import follow
from lull.line_origins import UNCLEAR, LineOrigins
from lull.list_tab import ListTab
from lull.session_files import StoredFiles
from lull.suggestions import Suggestion, best
from lull.vim import Vim

MOST_CHANGES = 12  # to list before applying them
COMMANDS = (
    Suggestion("w", "w", "apply the changes"),
    Suggestion("wq", "wq", "apply them and close"),
    Suggestion("q", "q", "close the explorer"),
    Suggestion("q!", "q!", "close and drop changes"),
    Suggestion("e", "e", "read again from disk"),
    Suggestion("e!", "e!", "read again and drop changes"),
    Suggestion("new", "new", "start an empty note"),
    Suggestion("noh", "noh", "clear the search highlights"),
    Suggestion("qa", "qa", "close Lull"),
)


class Explorer(ListTab):
    """window has what the explorer needs from it: say, show_status, open_note,
    note_path, open_notes, start_note, files_moved, correct_addresses, close_panel,
    quit and quit_anyway."""

    name = "Files"
    icon = "folder-symbolic"

    def __init__(self, window, root, looks, suggestion_list):
        super().__init__(window, looks)
        self.root = root
        self._loaded = False
        self._left = None  # how the last session left it, until it is loaded
        self._shown = {}  # every path in the list as read from disk: is it a folder?
        self._open = set()  # folders whose contents are in the list
        self._last = ""  # the key before this one
        self._yanked = False  # was the last thing to paste yanked, or cut?
        self._pasting = ""

        buffer, view = self._buffer, self.view
        self._origins = LineOrigins(buffer)

        view.set_tab_width(INDENT)
        view.set_indent_width(INDENT)
        view.set_insert_spaces_instead_of_tabs(True)
        view.set_auto_indent(True)  # so that o stays in the same folder
        view.unsaved_rows = self._unsaved_rows

        self._vim = Vim(
            view,
            {
                "w": lambda _: self._save(),
                "w!": lambda _: self._save(),
                "wq": lambda _: self._save(close_after=True),
                "x": lambda _: self._save(close_after=True),
                "e": lambda _: self._read_again(),
                "e!": lambda _: self._load(self._cursor_path()),
                "q": lambda _: self._window.close_panel(),
                "q!": lambda _: self._drop_and_close(),
                "new": self._window.start_note,
                "qa": lambda _: self._window.quit(),
                "qa!": lambda _: self._window.quit_anyway(),
            },
            window.show_status,
            set_raw_anchor=lambda _mark: None,
            colors=looks.matches,
            follow=self._enter,
            back=lambda: False,
            reveal=lambda _everything: None,
            refuse=lambda: None,
            forward=lambda: False,
            suggestion_list=suggestion_list,
            complete=lambda typed: best(COMMANDS, typed, anywhere=False),
            mappings={"\\": window.close_panel},
            before_search=_SearchInFolders(self),
        )
        buffer.connect("changed", self._on_changed)
        buffer.connect("end-user-action", self._on_edited)

    # --- what the panel and the window ask for

    @property
    def has_changes(self):
        if not self._loaded:
            return False
        try:
            return self._find_changes().size > 0
        except Problem:
            return True

    def change_root(self, root):
        """Start over in another folder. show() will read it."""
        self.root = root
        self._loaded = False
        self._left = None
        self._shown, self._open = {}, set()

    @property
    def left(self):
        """What the session keeps of it, or None if it was never open."""
        if not self._loaded:
            return self._left
        # Some folders may be gone from the disk.
        folders = sorted(path for path in self._open if path in self._shown)
        return StoredFiles(folders, self._cursor_path())

    @left.setter
    def left(self, left):
        """Before it is shown."""
        self._left = left

    def show(self):
        """Open where it was left, or at the open note the first time."""
        if self._left and not self._loaded:
            self._open = set(self._left.folders)
            self._load(self._left.place)
        elif not self._loaded:
            note = self._window.note_path
            if note and self.root in note.parents:
                self._open |= {path for path in note.parents if path != self.root}
            self._load(note)
        else:
            self.refresh()

    def refresh(self):
        """Keep up with the disk and with which note is open."""
        if not self.has_changes:
            before = self._texts(), self._origins.of
            self._shown = {}
            rows = self._list(self.root, 0)
            now = [text for text, _ in rows], [origin for _, origin in rows]
            if now != before:
                self._load(self._cursor_path())
                return
        self._color()

    def handle_key(self, keyval, state):
        """Must see every key first, like Vim's."""
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        code = Gdk.keyval_to_unicode(keyval)
        char = chr(code) if code else ""
        if self._take_answer(char, ctrl):
            return True

        commanding = not (self._vim.typing or self._vim.inserting or ctrl)
        if char:
            twice = commanding and char == self._last and char in "dy"
            self._last = char if commanding and not twice else ""
            self._pasting = char if commanding and char in "pP" else ""
            self._origins.inserted = None
            self._origins.copying = bool(self._pasting) and self._yanked
            if twice and self._is_open(self._row()) and not self._close(self._row()):
                self._vim.cancel()
                return True
            if commanding and char in "yY":
                self._yanked = True
            elif commanding and char in "dDcCxXsS":
                self._yanked = False
            elif commanding and char == "o":
                # Before the next key, but after vim has made the new line.
                GLib.idle_add(self._indent_new_line, priority=GLib.PRIORITY_HIGH)
        return self._vim.handle_key(keyval, state)

    @property
    def open_folders(self):
        return self._open

    # --- the list

    def _load(self, place=None):
        """Read the folder again, and put the cursor on the line of a path."""
        self._loaded = True
        self._shown = {}
        rows = self._list(self.root, 0)
        buffer, origins = self._buffer, self._origins
        origins.paused = True
        # Undo must not go back to before this. It would be a list of old files.
        buffer.begin_irreversible_action()
        buffer.set_text("\n".join(text for text, _ in rows))
        buffer.end_irreversible_action()
        origins.reset([origin for _, origin in rows])
        origins.paused = False
        self._color()
        self._go_to(origins.of.index(place) if place in self._shown else 0)

    def _list(self, folder, depth):
        """The lines for what is in a folder: their text and origin."""
        try:
            with os.scandir(folder) as found:
                entries = [(entry.name, entry.is_dir()) for entry in found]
        except OSError as error:
            self._window.say(f"can't read {folder.name}: {error.strerror}")
            return []
        rows = []
        entries.sort(key=lambda entry: (not entry[1], entry[0].lower()))
        for name, is_folder in entries:
            if not _listable(name):
                continue
            path = folder / name
            self._shown[path] = is_folder
            text = _line_for(name, is_folder, depth)
            rows.append((text, path))
            if is_folder and path in self._open:
                rows += self._list(path, depth + 1)
        return rows

    def _enter(self):
        """Open the note or folder on this line."""
        row = self._row()
        if not self._texts()[row].strip():
            return True
        origin = self._origins.of[row]
        if origin is None or origin is UNCLEAR:
            self._window.say("not there yet: :w first")
        elif not self._shown.get(origin, False):
            self._window.open_note(origin)  # the cursor stays here
        elif self._is_open(row):
            self._close(row)
        else:
            self._open_folder(row)
        return True

    def _is_open(self, row):
        return self._origins.of[row] in self._open

    def _open_folder(self, row):
        if self._origins.of.count(self._origins.of[row]) > 1:
            self._window.say("this is a copy: :w first")
            return
        self._unfold(row)
        self._color()
        self._go_to(row)

    def _close(self, row):
        """Returns False if there are changes in the folder, which would be lost."""
        if not self._fold(row):
            self._window.say("there are changes in this folder: :w first")
            return False
        self._color()
        self._go_to(row)
        return True

    def _unfold(self, row):
        folder = self._origins.of[row]
        self._open.add(folder)
        rows = self._list(folder, _depth(self._line(row)) + 1)
        if rows:
            text = "".join(f"\n{text}" for text, _ in rows)
            self._change_quietly(lambda: self._buffer.insert(self._line_end(row), text))
            self._origins.show(row + 1, [origin for _, origin in rows])

    def _fold(self, row, remember=True):
        """Returns False if there are changes in the folder. remember its lines if they
        may have been copied."""
        folder, texts = self._origins.of[row], self._texts()
        depth = _depth(texts[row])
        last = row
        while last + 1 < len(texts) and _depth(texts[last + 1]) > depth:
            last += 1
        inside = range(row + 1, last + 1)
        origins = [self._origins.of[line] for line in inside]
        expected = [path for path in self._shown if folder in path.parents]
        same = sorted(filter(None, origins), key=str) == sorted(expected, key=str)
        if not same or not all(
            texts[line].strip().rstrip("/") == origin.name
            and _depth(texts[line]) - depth == len(origin.relative_to(folder).parts)
            for line, origin in zip(inside, origins, strict=True)
        ):
            return False
        self._open.discard(folder)
        for path in expected:
            self._open.discard(path)
            del self._shown[path]
        if inside:
            self._origins.hide(row + 1, last, remember)
            ends = self._line_end(row), self._line_end(last)
            self._change_quietly(lambda: self._buffer.delete(*ends))
        return True

    def _change_quietly(self, change):
        """Opening and closing folders is no edit. Undoing it would look like one."""
        self._origins.paused = True
        self._buffer.begin_irreversible_action()
        change()
        self._buffer.end_irreversible_action()
        self._origins.paused = False

    def fold_for_search(self, fold, unfold):
        """Close and open folders without moving the cursor. Those that were cut or
        copied stay as they are."""
        for folders, change in (
            (sorted(fold, reverse=True), lambda row: self._fold(row, remember=False)),
            (sorted(unfold), self._unfold),
        ):
            for folder in folders:
                if self._origins.of.count(folder) == 1:
                    change(self._origins.of.index(folder))
        if fold or unfold:
            self._color()

    def _on_changed(self, _buffer):
        if not self._origins.paused:
            self._color()

    # --- editing help

    def _on_edited(self, _buffer):
        """Give pasted lines the indentation of the place where they are now. This
        still belongs to the paste, so one undo takes back both."""
        pasting, self._pasting = self._pasting, ""
        if not pasting or not self._origins.inserted:
            return
        first, last = self._origins.inserted
        texts = self._texts()
        while not texts[first].strip():
            if first == last:
                return
            first += 1
        beside = first - 1 if pasting == "p" else last + 1
        depth = 0
        if 0 <= beside < len(texts) and texts[beside].strip():
            depth = _depth(texts[beside])
            if pasting == "p" and self._is_open(beside):
                depth += 1
        shift = (depth - _depth(texts[first])) * INDENT
        for row in range(first, last + 1):
            start = self._line_start(row)
            if shift > 0 and texts[row].strip():
                self._buffer.insert(start, " " * shift)
            elif shift < 0:
                end = start.copy()
                spaces = len(texts[row]) - len(texts[row].lstrip(" "))
                end.forward_chars(min(-shift, spaces))
                self._buffer.delete(start, end)

    def _indent_new_line(self):
        """After o on an open folder, the new line belongs in it."""
        row = self._row()
        blank = not self._texts()[row].strip()
        if self._vim.inserting and row and blank and self._is_open(row - 1):
            self._buffer.insert_at_cursor(" " * INDENT)
        return GLib.SOURCE_REMOVE

    # --- applying the changes

    def _find_changes(self):
        texts, origins = self._texts(), self._origins.of
        if len(texts) != len(origins):
            raise Problem("lost track of the lines: :e! reads them again")
        for text, origin in zip(texts, origins, strict=True):
            if origin is UNCLEAR and text.strip():
                name = text.strip()
                raise Problem(
                    f"there are several {name}, so I can't tell which this is"
                )
        return find_changes(self.root, texts, origins, self._shown)

    def _save(self, close_after=False):
        try:
            changes = self._find_changes()
        except Problem as problem:
            self._window.say(str(problem))
            return
        if not changes.size:
            self._window.say("no changes")
            if close_after:
                self._window.close_panel()
            return
        if changes.size == len(changes.new):
            self._apply(changes, close_after)  # nothing that is there already changes
            return
        texts = {note.path: note.text for note in self._window.open_notes if note.path}
        images = follow(self.root, changes, texts)
        changes = changes.along(images.moves)
        lines = changes.describe(self.root)
        lines += [
            f"correct the image paths in  {path.relative_to(self.root)}"
            for path in sorted(images.fixes)
        ]
        if len(lines) > MOST_CHANGES:
            more = len(lines) - MOST_CHANGES
            lines = [*lines[:MOST_CHANGES], f"and {more} more"]
        broken = find_broken(self.root, changes, texts, images.fixes)
        if broken.fixes or broken.lost:
            lines.append("")
        if broken.fixes:
            lines.append(describe("correct", broken.fixable, self.root))
        if broken.lost:
            lines.append(describe("this breaks", broken.lost, self.root))
        self._question.set_label("\n".join(lines))
        self._question.set_visible(True)
        without = partial(self._apply, changes, close_after, images.fixes)
        if not broken.fixes:
            self._ask("apply these changes? y / n", {"y": without})
            return
        fixes = {
            path: images.fixes.get(path, {}) | broken.fixes.get(path, {})
            for path in images.fixes.keys() | broken.fixes.keys()
        }
        answers = {"y": partial(self._apply, changes, close_after, fixes), "n": without}
        prompt = "apply these changes? y yes, n without correcting links, Esc cancel"
        self._ask(prompt, answers)

    def _apply(self, changes, close_after, fixes=None):
        try:
            apply(self.root, changes, _trash)
        except OSError as error:
            self._window.say(f"stopped: {error.strerror or error}")
            return
        self._open = {changes.relocate(path) for path in self._open}
        problems = [
            self._window.files_moved(changes),
            self._window.correct_addresses(fixes or {}),
        ]
        self._load(changes.targets.get(self._row()))
        self._window.say("; ".join(filter(None, problems)) or "done")
        if close_after:
            self._window.close_panel()

    def _read_again(self):
        if self.has_changes:
            self._window.say("unsaved changes: :w first, or :e! to drop them")
        else:
            self._load(self._cursor_path())

    def drop_changes(self):
        if self._loaded:
            self._load(self._cursor_path())

    def _drop_and_close(self):
        self.drop_changes()
        self._window.close_panel()

    # --- lines of the text

    def _color(self):
        """Folders, the current note and closed ones differ. Other open notes and new
        lines are normal text."""
        current = self._window.note_path
        others = {note.path for note in self._window.open_notes}
        self._buffer.remove_all_tags(*self._buffer.get_bounds())
        for row, text in enumerate(self._texts()):
            ends = self._line_start(row), self._line_end(row)
            if text.rstrip().endswith("/"):
                self._buffer.apply_tag(self._folder_tag, *ends)
                continue
            origin = self._origins.of[row] if row < len(self._origins.of) else None
            if origin is not None and origin is not UNCLEAR:
                if origin == current:
                    self._buffer.apply_tag(self._current_tag, *ends)
                elif origin not in others:
                    self._buffer.apply_tag(self._closed_tag, *ends)

    def _unsaved_rows(self):
        """The lines of notes with unsaved changes, for a dot beside them."""
        notes = self._window.open_notes
        unsaved = {note.path for note in notes if note.path and note.modified}
        origins = enumerate(self._origins.of)
        return {row for row, origin in origins if origin in unsaved}

    def _line(self, row):
        ends = self._line_start(row), self._line_end(row)
        return self._buffer.get_text(*ends, True)

    def _cursor_path(self):
        origin = self._origins.of[self._row()]
        return None if origin is UNCLEAR else origin

    def _go_to(self, row):
        """Put the cursor on the name, after the indentation."""
        where = self._line_start(row)
        text = self._texts()[row]
        where.forward_chars(len(text) - len(text.lstrip(" ")))
        self._buffer.place_cursor(where)
        self._scroll_to_cursor()


class _SearchInFolders:
    """Opens closed folders with a match in them. Those that no longer match while
    typing goes on are closed again."""

    def __init__(self, explorer):
        self._explorer = explorer
        self._found = []  # everything in the folder: the line it would get, and its path
        self._opened = set()  # by the search that is being typed

    def begin(self):
        self._found = _find_everything(self._explorer.root)
        self._opened = set()

    def type(self, pattern):
        wanted = self._closed_with_match(pattern, self._opened)
        self._explorer.fold_for_search(self._opened - wanted, wanted - self._opened)
        self._opened = wanted

    def cancel(self):
        self.type(None)

    def repeat(self, pattern):
        """After Enter, or for n. What is open now stays open."""
        self._opened = set()
        self._found = _find_everything(self._explorer.root)
        self._explorer.fold_for_search((), self._closed_with_match(pattern, ()))

    def _closed_with_match(self, pattern, opened):
        """The folders to open, without those that were open before the search."""
        if pattern is None:
            return set()
        root = self._explorer.root
        folders = set()
        for line, path in self._found:
            if path.parent not in folders and pattern.search(line):
                folders.update(one for one in path.parents if root in one.parents)
        return folders - (self._explorer.open_folders - set(opened))


def _line_for(name, is_folder, depth):
    return " " * INDENT * depth + name + ("/" if is_folder else "")


def _find_everything(root):
    """What the list would show with every folder open: lines and their paths."""
    found = []
    for place, folders, files in os.walk(root):
        folders[:] = filter(_listable, folders)  # it goes on into these
        folder = Path(place)
        depth = len(folder.relative_to(root).parts)
        for names, are_folders in ((folders, True), (files, False)):
            for name in filter(_listable, names):
                found.append((_line_for(name, are_folders, depth), folder / name))
        if len(found) > MOST_SEARCHED:
            break
    return found


def _depth(text):
    text = text.expandtabs(INDENT)
    return (len(text) - len(text.lstrip())) // INDENT


def _listable(name):
    """Hidden files stay out, and so do the rare names that a line of text can't show
    exactly."""
    if name.startswith(".") or name != name.strip() or len(name.splitlines()) != 1:
        return False
    return "\t" not in name and name.isprintable()


def _trash(path):
    try:
        Gio.File.new_for_path(str(path)).trash(None)
    except GLib.Error as error:
        raise OSError(error.message) from error
