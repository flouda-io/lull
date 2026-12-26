# SPDX-License-Identifier: GPL-3.0-or-later
"""The notes in the vault's templates folder, whose text :template puts in a note."""

from lull.broken_links import name_links
from lull.files import as_text, find_notes, read

FOLDER = "templates"


def template_names(root):
    """Without .md, and with the folders inside templates/ that they are in."""
    folder = root / FOLDER
    return [
        str(path.relative_to(folder)).removesuffix(".md") for path in find_notes(folder)
    ]


def template_text(root, name, note):
    """The text for the note with this path, or None if there is no such template. Its
    links and images lead to the same places as in the template. Raises OSError or
    UnicodeDecodeError."""
    path = root / FOLDER / f"{name.removesuffix('.md')}.md"
    data = read(path)
    if data is None:
        return None
    return name_links(as_text(data), path.parent, note, (), images=True).strip("\n")


def use_template(window, name):
    """:template name. The text goes on the cursor's line if that is empty, or else
    below it."""
    if not window.note_view.get_editable():
        window.refuse_edit()
        return
    if not name:
        names = template_names(window.folder)
        first = f"save a note in {FOLDER}/ first, to use it as a template"
        window.say(f"which one? Such as :template {names[0]}" if names else first)
        return
    note = window.note
    try:
        # Until a note has a name, its links start in the vault's root.
        path = note.path or window.folder / "new.md"
        text = template_text(window.folder, name, path)
    except (OSError, UnicodeDecodeError) as error:
        window.say(f"can't read {name}: {getattr(error, 'strerror', '') or 'no text'}")
        return
    if not text:
        window.say(f"{'no such template' if text is None else 'nothing in it'}: {name}")
        return
    _insert(note, text)


def _insert(note, text):
    buffer = note.buffer
    start = buffer.get_iter_at_mark(buffer.get_insert())
    start.set_line_offset(0)
    end = start.copy()
    if not end.ends_line():
        end.forward_to_line_end()
    place = start.get_offset()
    buffer.begin_user_action()
    if buffer.get_text(start, end, True).strip():
        place = end.get_offset() + 1
        buffer.insert(end, f"\n{text}")
    else:
        buffer.delete(start, end)
        buffer.insert(start, text)
    buffer.end_user_action()
    buffer.place_cursor(buffer.get_iter_at_offset(place))
    note.preview.flush()
    note.view.scroll_mark_onscreen(buffer.get_insert())
