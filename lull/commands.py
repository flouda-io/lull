# SPDX-License-Identifier: GPL-3.0-or-later
"""What the ":" commands of a note do. completions.py has the list for suggestions, and
explorer.py the commands of the file list."""

import re
from pathlib import Path

from lull.files import read
from lull.templates import use_template

HELP = Path(__file__).resolve().parent.parent / "README.md"


def note_commands(window):
    """Each gets what was typed after its name."""
    save, edit, close = window.save_note, window.edit, window.quit
    set_mode, hide_marks = window.set_mode, window.set_hide_marks
    return {
        "w": save,
        "w!": lambda name: save(name, force=True),
        "wq": lambda name: save(name) and close(),
        "x": lambda name: save(name) and close(),
        "new": window.start_note,
        "vault": window.go_to_vault,
        "e": edit,
        "e!": lambda name: edit(name, force=True),
        "q": lambda _: close(),
        "q!": lambda _: close(drop_this=True),
        "bd": lambda _: window.close_note(),
        "bd!": lambda _: window.close_note(force=True),
        "wa": lambda _: window.save_all(),
        "wqa": lambda _: window.save_all() and close(),
        "xa": lambda _: window.save_all() and close(),
        "qa": lambda _: close(),
        "qa!": lambda _: window.quit_anyway(),
        "live": lambda _: set_mode("live"),
        "read-only": lambda _: set_mode("read-only"),
        "readonly": lambda _: set_mode("read-only"),
        "source": lambda _: set_mode("source"),
        "hide": lambda _: hide_marks(True),
        "dim": lambda _: hide_marks(False),
        "retab": lambda _: _retab(window),
        "clear-history": lambda _: window.clear_history(),
        "clear-history!": lambda _: window.clear_history(sure=True),
        "template": lambda name: use_template(window, name),
        "help": lambda _: _help(window),
        "h": lambda _: _help(window),
        "hjkl": lambda _: window.say("you know you can use `w`, right?"),
        "width": lambda typed: _set_line_length(window, typed),
    }


def _help(window):
    """Lull's README in a note without a name, to read, change or save."""
    try:
        text = (read(HELP) or b"").decode()
    except (OSError, UnicodeDecodeError):
        text = ""
    if not text:
        window.say(f"can't read {HELP}")
        return
    for note in window.open_notes:
        if not note.path and note.text == text:
            break  # it is open already
    else:
        note = window.new_note()
        note.fill(text, None)
    window.go_to_note(note)


def _set_line_length(window, typed):
    """:width 100 makes lines about that many characters long."""
    if typed:
        if not typed.isdecimal() or not 40 <= int(typed) <= 200:
            window.say("a number from 40 to 200, such as :width 100")
            return
        window.set_line_length(int(typed))
    window.say(f"about {window.line_length} characters per line")


def _retab(window):
    """Turn the tabs a note already has into spaces. One undo brings them back."""
    view = window.note_view
    if not view.get_editable():
        window.refuse_edit()
        return
    buffer, width = view.get_buffer(), view.get_tab_width()
    text = buffer.get_text(*buffer.get_bounds(), True)
    tabs = [match.start() for match in re.finditer("\t", text)]
    buffer.begin_user_action()
    # From the end, so that the earlier positions stay right.
    for offset in reversed(tabs):
        line_start = text.rfind("\n", 0, offset) + 1
        column = len(text[line_start:offset].expandtabs(width))
        start = buffer.get_iter_at_offset(offset)
        end = buffer.get_iter_at_offset(offset + 1)
        buffer.delete(start, end)
        buffer.insert(start, " " * (width - column % width))
    buffer.end_user_action()
    window.say(f"tabs replaced: {len(tabs)}")
