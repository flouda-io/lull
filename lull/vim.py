# SPDX-License-Identifier: GPL-3.0-or-later
"""The only way into vim, so it can be extended or replaced in one place."""

import re

from gi.repository import Gdk, GLib, GObject, Gtk, GtkSource

from lull import text_objects
from lull.command_line import CommandLine
from lull.key_sequence import KeySequence
from lull.search import Search
from lull.vim_block import VisualBlock
from lull.vim_memory import VimMemory
from lull.yank_flash import YankFlash

# Keys that fill vim's own register, so p stops pasting the last block.
YANKING = set("ydcxsYDCXS")
# Keys that start a change, which . would then repeat.
CHANGING = set("dcxspDCXSPiIaAoOrRJ~<>=g")
CLIPBOARD = '"+'  # typed before a key such as y, it means the system clipboard
# :s with any range, such as :s/a/b/ or :%s#a#b#g.
SUBSTITUTE = re.compile(r":.*?s[^\w\s]")
WRITING = set("iIaAoOpP")  # keys that put new text at the cursor
EDITING = "iIaAoOsScCdDxXpPrRJ~.u&<>="  # what read-only mode refuses
G_EDITING = "uU~?qJpPiI&"  # the same, after a g
EDITING_KEYS = (Gdk.KEY_Delete, Gdk.KEY_KP_Delete, Gdk.KEY_Insert)
# Such as diw or yi", or only iw in visual mode.
TEXT_OBJECT = re.compile(r"(g[uU~]|[ydc<>=])?\d*([ia])(.?)", re.DOTALL)
# What does the same to a selection as gu does before a motion.
IN_VISUAL = {"gu": "u", "gU": "U", "g~": "~"}
# Vim runs these even when Escape follows, and y Escape would empty the clipboard.
# So they wait here until the next key.
HELD_BACK = "y<>="
# The name of replace mode, in the language GtkSourceView shows it in.
REPLACE = GLib.dgettext("gtksourceview-5", "-- REPLACE --")


class Vim:
    """GtkSourceView's vim input, plus visual block and our own ":" commands.

    commands maps a name such as "w" to a function taking the argument text.
    Commands we don't know go on to the built-in ones (:s, :42, :noh...).
    colors has the looks of a search "match" and of the "current" match.
    set_raw_anchor is told where a block starts, so its lines can be shown raw.
    follow opens links, back and forward move between the places they were used.
    They return False when there is nothing to do.
    suggestion_list shows what complete(typed) returns for a ":" line.
    mappings are more keys for normal mode: a character to a function.
    older and newer are for u and Ctrl+R when there is no edit left to undo or redo.
    paste_image(after) returns False if there is no image in the clipboard.
    before_search can add text before it is searched, see Search.
    memory is what several of these share, so that text cut in one pastes in another.
    reveal(True) must show all hidden text until reveal(False).
    refuse is called for keys that would edit a view that is not editable.
    """

    def __init__(
        self,
        view,
        commands,
        on_status,
        set_raw_anchor,
        colors,
        follow,
        back,
        reveal,
        refuse,
        forward,
        suggestion_list,
        complete,
        mappings,
        before_search=None,
        memory=None,
        older=None,
        newer=None,
        paste_image=None,
    ):
        self._view = view
        self._commands = commands
        self._on_status = on_status
        self._follow = follow
        self._back = back
        self._forward = forward
        self._mappings = mappings
        self._older = older
        self._newer = newer
        self._paste_image = paste_image
        self._reveal = reveal
        self._refuse = refuse
        # Yanks go to the clipboard, deleted text stays here. p pastes the newest.
        self._memory = memory = memory or VimMemory()
        self._repeat_pastes = False  # would . paste the clipboard?
        self._keys = KeySequence()
        self._register = ""  # a register typed before the current command
        self._held = ""  # an operator the built-in vim has not seen yet
        self._context = GtkSource.VimIMContext.new()
        self._search = Search(
            view, colors, self._go_to, on_status, memory, before_search
        )
        self._block = VisualBlock(view, self._send_key, set_raw_anchor, memory)
        self._flash = YankFlash(view)
        self._command_line = CommandLine(
            view, suggestion_list, complete, self._run_command, on_status, memory
        )

        keys = Gtk.EventControllerKey.new()
        keys.set_im_context(self._context)
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        view.add_controller(keys)
        self._context.set_client_widget(view)

        self._context.connect("execute-command", self._on_execute)
        self._context.connect("notify::command-bar-text", self._on_notify)
        self._context.connect("notify::command-text", self._on_notify)

    @property
    def inserting(self):
        """Is text being typed into the note?"""
        return bool(self._bar) and not self._in_visual and not self.typing

    @property
    def typing(self):
        """Is the bottom line being typed in, by a search or a ":" command?"""
        ours = self._search.typing or self._command_line.typing
        return ours or self._bar.startswith(":")

    @property
    def status(self):
        """The mode or the line being typed, then a remark or a half-typed command."""
        if self._search.typing:
            return self._search.status
        if self._command_line.typing:
            return self._command_line.status
        bar = self._bar
        if not bar:
            bar = "visual block" if self._block.active else "normal"
        elif bar.startswith("-- "):
            bar = bar.strip("- ").lower()
        return bar, self._pending.replace(CLIPBOARD, "")

    def handle_key(self, keyval, state):
        """Must see every key first. True means the key is used up."""
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        code = Gdk.keyval_to_unicode(keyval)
        char = chr(code) if code else ""
        if self._search.typing:
            if not _is_modifier(keyval):
                self._search.type(keyval, char, ctrl)
            return True

        if self._command_line.typing:
            if not _is_modifier(keyval):
                shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
                self._command_line.type(keyval, char, ctrl, shift)
            return True

        self._finish_block_insert()
        other = Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK
        if state & other:
            return False
        if not self._view.get_editable() and self._would_edit(keyval, char, ctrl):
            if not self._bar and not self._block.active:
                self._send_key(Gdk.KEY_Escape)  # forget a count or a register
            self._keys.reset()
            self._refuse()
            return True
        if self._view.rows_past_end and not self._stays_past_end(keyval, char, ctrl):
            self._settle_past_end(keyval, char, ctrl)
        if ctrl and char == "C":
            self._copy_selection()
            return True
        if ctrl and char == "V" and self._paste_image:
            self._paste_anywhere()
            return True
        if self._block.active or (self._bar and not self._in_visual):
            self._keys.reset()
        elif self._keys.feed(char, ctrl, self._in_visual):
            if self._text_object():
                return True
            self._release_operator(keyval, char, ctrl)
            return False  # vim is waiting for exactly this key
        if not ctrl and self._move_past_end(keyval, char):
            return True
        self._register = self._pending
        if char == "%" and not ctrl and self._match():
            return True
        if char in tuple(HELD_BACK) and not (ctrl or self._bar or self._block.active):
            self._held = char
            return True
        if not ctrl and self._put_image(char):
            return True
        self._flash_yank("" if ctrl else char)
        if char and not ctrl:
            self._choose_register(char)
        if self._handle_search(keyval, char, ctrl):
            return True

        if self._bar:
            return False  # insert, visual, or a ":" line being typed
        if self._block.active:
            yanks = char == "y" and not ctrl and not self._block.waiting
            ranges = self._block.ranges()
            used = self._block.handle(keyval, char, ctrl)
            if yanks:
                self._copy("\n".join(self._memory.block))
                self._flash.show(ranges)
            self._on_status()
            return used
        if self._pending:
            return False
        buffer = self._view.get_buffer()
        if ctrl:
            if char == "v":
                self._block.start()
                self._on_status()
                return True
            if char == "i":
                return self._forward()
            if char == "r" and self._newer and not buffer.get_can_redo():
                self._newer()
                return True
            return char == "o" and self._back()
        if keyval == Gdk.KEY_Tab:  # the same as Ctrl+I, as in a terminal
            if not self._forward():
                self._send_key(Gdk.KEY_i, ctrl=True)
            return True
        if char == "u" and self._older and not buffer.get_can_undo():
            self._older()
            return True
        if char in self._mappings:
            self._mappings[char]()
            return True
        if char == ":":
            self._command_line.begin()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            return self._follow()
        if char in ("p", "P") and self._memory.block:
            self._block.paste(after=char == "p")
            return True
        return False

    @property
    def after_caret(self):
        """How many letters of the line being typed come after the caret."""
        if self._search.typing:
            return self._search.after_caret
        return self._command_line.after_caret if self._command_line.typing else 0

    @property
    def ready(self):
        """Is no text being typed, and no command half typed?"""
        half = self._keys.waiting or self._pending or self._block.waiting
        return not (self.typing or self.inserting or half)

    def show_matches(self):
        """Of the last search, as n would. Returns where each starts and ends."""
        return self._search.show_matches()

    def cancel(self):
        """Drop a half-typed command."""
        self._keys.reset()
        self._held = ""
        self._send_key(Gdk.KEY_Escape)

    def leave(self):
        """Back to normal mode, before another note comes into sight."""
        if self.ready and not (self._bar or self._block.active):
            return
        if not self.handle_key(Gdk.KEY_Escape, Gdk.ModifierType(0)):
            self._send_key(Gdk.KEY_Escape)

    def _would_edit(self, keyval, char, ctrl):
        """For read-only mode. GTK refuses to edit too, but without saying why."""
        in_visual = self._in_visual
        if self._bar and not in_visual:
            return False  # a ":" line
        if self._keys.waiting or self._block.waiting:
            return self._keys.typed == "g" and char in tuple(G_EDITING)
        if ctrl:
            return char in tuple("raxzZ")
        if (in_visual or self._block.active) and char in tuple("iaoO"):
            return False  # they change the selection
        return char in tuple(EDITING) or keyval in EDITING_KEYS

    def _stays_past_end(self, keyval, char, ctrl):
        """j, k, or a count for them."""
        if self._bar or self._block.active or ctrl:
            return False
        counts = char.isdigit() and (char != "0" or bool(self._pending))
        return counts or char in tuple("jk") or keyval in (Gdk.KEY_Down, Gdk.KEY_Up)

    def _move_past_end(self, keyval, char):
        """j goes on below the last line, and k comes back."""
        down = char == "j" or keyval == Gdk.KEY_Down
        up = char == "k" or keyval == Gdk.KEY_Up
        pending, rows = self._pending, self._view.rows_past_end
        if not self._view.get_editable():
            return False
        if not (down or up) or self._bar or self._block.active:
            return False
        if pending and not pending.isdigit():
            return False  # the second key of something like "a
        if not rows:
            buffer = self._view.get_buffer()
            cursor = buffer.get_iter_at_mark(buffer.get_insert())
            if up or cursor.get_line() < buffer.get_line_count() - 1:
                return False
        count = int(pending or 1)
        if pending:
            self._send_key(Gdk.KEY_Escape)
        if up and count > rows:
            # The rest of the way is through the text.
            self._view.go_past_end(0)
            for digit in str(count - rows):
                self._send_key(Gdk.unicode_to_keyval(ord(digit)))
            self._send_key(Gdk.KEY_k)
        else:
            self._view.go_past_end(rows + count if down else rows - count)
        return True

    def _settle_past_end(self, keyval, char, ctrl):
        """The caret is below the last line. Add lines up to it if this key writes
        there, or else go back to the last line."""
        if _is_modifier(keyval):
            return  # only a Shift on its way to a capital
        rows = self._view.rows_past_end
        self._view.go_past_end(0)
        if self._bar:
            inserting = self.inserting
            writes = inserting and (char.isprintable() or char in "\r\t")
        else:
            writes = char in WRITING and not self._block.active and not self._pending
        if ctrl or not char or not writes:
            return
        if char == "o" and not self._bar:
            rows -= 1  # o adds the last one itself
        buffer = self._view.get_buffer()
        buffer.begin_user_action()
        buffer.insert(buffer.get_end_iter(), "\n" * rows)
        buffer.end_user_action()
        buffer.place_cursor(buffer.get_end_iter())
        self._view.scroll_mark_onscreen(buffer.get_insert())

    def _handle_search(self, keyval, char, ctrl):
        """The keys that start, repeat or clear a search."""
        bar, pending = self._bar, self._pending
        in_visual = self._in_visual
        if bar and not in_visual or self._block.waiting:
            return False
        escape = keyval == Gdk.KEY_Escape or (ctrl and char in ("[", "c"))
        if escape and not bar:
            self._search.clear()
            return False  # vim may have something to cancel too
        if ctrl or not char or char not in "/?nN*#":
            return False
        count = 1
        if pending:
            if not pending.isdigit() or in_visual:
                return False  # the second key of something like fn
            count = int(pending)
            self._send_key(Gdk.KEY_Escape)
        if char in "/?":
            self._search.begin(backward=char == "?")
        elif char in "nN":
            self._search.repeat(reverse=char == "N", count=count)
        else:
            self._search.word(backward=char == "#", count=count)
        return True

    def _go_to(self, offset):
        """Move with real vim keys, so Ctrl+O and visual mode know about it."""
        buffer = self._view.get_buffer()
        where = buffer.get_iter_at_offset(offset)
        column = where.get_line_offset()
        keys = f"{where.get_line() + 1}G0" + (f"{column}l" if column else "")
        for char in keys:
            self._send_key(Gdk.unicode_to_keyval(ord(char)))
        cursor = buffer.get_iter_at_mark(buffer.get_insert())
        if cursor.get_offset() != offset and not self._bar:
            buffer.place_cursor(buffer.get_iter_at_offset(offset))

    # --- text objects

    def _text_object(self):
        """Take the keys the built-in vim gets wrong or doesn't know. It has no
        text objects in visual mode, and only knows them after c and d."""
        typed = TEXT_OBJECT.fullmatch(self._keys.typed)
        visual = self._in_visual
        if not typed or bool(typed[1]) == visual:
            return False
        operator, which, kind = typed.groups()
        built_in = operator in ("c", "d")
        if not kind:
            return not built_in  # wait for the next key
        if built_in and kind in "ps":
            return False
        self._held = ""
        text, at = self._text(), self._cursor_offset()
        found = text_objects.find(text, at, which == "a", kind)
        if visual:
            if found and found.start < found.end:
                self._select(found)
            return True
        if built_in and found and self._help_built_in(text, at, which, kind):
            return False
        self._send_key(Gdk.KEY_Escape)
        if found:
            self._operate(operator, found)
        return True

    def _release_operator(self, keyval, char, ctrl):
        """The next key is here, so vim can have the operator. Escape drops it."""
        if not self._held or _is_modifier(keyval):
            return
        operator, self._held = self._held, ""
        if not ctrl and char != "\x1b":
            self._flash_yank(operator)
            self._choose_register(operator)
            self._type(operator)

    def _help_built_in(self, text, at, which, kind):
        """Put the cursor where the built-in c and d find the right text. They are
        better than our own way, because . can repeat them. False if they can't."""
        if kind == "w" or (kind == "W" and which == "a"):
            return True
        if kind == "W":
            word = text_objects.find(text, at, False, "W")
            if text[word.start].isspace():
                return True
            cursor, works = word.start, word.end - word.start > 1
        elif kind in text_objects.QUOTES:
            first, last = text_objects.quoted(text, at, kind)
            cursor, works = last, text.rfind(kind, 0, last) == first
            if kind == "`":  # it doesn't notice when it is on one of these
                cursor = last - 1
                works = works and cursor > first and text[cursor] != "'"
        else:
            pair = text_objects.BRACKETS[kind]
            if kind == "B":
                return False  # it only knows { and }
            _, cursor = text_objects.enclosing(text, at, pair)
            works = True
        if works:
            buffer = self._view.get_buffer()
            buffer.place_cursor(buffer.get_iter_at_offset(cursor))
        return works

    def _select(self, found):
        """Change the selection of visual mode. This moves both of its ends."""
        self._type("V" if found.linewise else "v")
        if self._pending:
            self._type("oo")  # forget a count
        self._go_to(found.start)
        self._type("o")
        self._go_to(found.end - 1)

    def _operate(self, operator, found):
        """Use an operator from normal mode, by selecting the text first."""
        cursor = self._cursor_offset()
        scroll = self._view.get_vadjustment()
        scrolled = scroll.get_value()
        buffer = self._view.get_buffer()
        if found.start == found.end and operator != "c":
            return
        buffer.place_cursor(buffer.get_iter_at_offset(found.start))
        if found.start == found.end:
            self._type("i")
            return
        self._type("V" if found.linewise else "v")
        self._go_to(found.end - 1)
        register = re.search(r'"(.)', self._register)
        if register:
            self._type(register[0])
        self._flash_yank(operator)
        self._choose_register(operator[0])
        self._type(IN_VISUAL.get(operator, operator))
        if operator == "y":
            # Vim would go to the start of the text. Staying put is calmer.
            buffer.place_cursor(buffer.get_iter_at_offset(cursor))
            scroll.set_value(scrolled)

    def _match(self):
        """% between brackets or quotes. 50% is left to the built-in vim."""
        if (self._bar and not self._in_visual) or self._pending:
            return False
        place = text_objects.match(self._text(), self._cursor_offset())
        if place is not None:
            self._go_to(place)
        return True

    def _text(self):
        buffer = self._view.get_buffer()
        return buffer.get_text(*buffer.get_bounds(), True)

    def _cursor_offset(self):
        """The character the cursor is on. A selection ends just after it."""
        buffer = self._view.get_buffer()
        cursor, other = (
            buffer.get_iter_at_mark(mark).get_offset()
            for mark in (buffer.get_insert(), buffer.get_selection_bound())
        )
        if cursor <= other:
            return cursor
        where = buffer.get_iter_at_offset(cursor)
        if where.starts_line():
            where.backward_line()  # after V, which hides the real column
            return where.get_offset()
        return cursor - 1

    def _type(self, keys):
        for char in keys:
            self._send_key(Gdk.unicode_to_keyval(ord(char)))

    # --- the clipboard

    def _choose_register(self, char):
        """Type "+ before a y, and before a p that should paste the clipboard."""
        visual, pending = self._in_visual, self._pending
        if (self._bar and not visual) or self._block.active:
            return
        if pending and not pending.isdigit():
            return  # the second key of something like dy, or after "a
        if char in YANKING:
            self._memory.block = []
            self._memory.paste_clipboard = char in "yY"

        yanks = char == "y" or (char == "Y" and not visual)
        pastes = char == "p" or (char == "P" and not visual)
        pastes = pastes and self._memory.paste_clipboard and not self._memory.block
        if char in CHANGING or pastes:
            self._repeat_pastes = pastes
        if yanks or pastes or (char == "." and self._repeat_pastes and not visual):
            self._type_clipboard()

    def _flash_yank(self, char):
        """Light up what this key yanks. y has a selection in visual mode only."""
        if self._in_visual:
            self._flash.expect(False)
            if char == "y":
                self._flash.show_selection()
        else:
            self._flash.expect(char in ("y", "Y") and not self._bar)

    def _type_clipboard(self):
        quote, plus = (Gdk.unicode_to_keyval(ord(char)) for char in CLIPBOARD)
        if self._send_key(quote) and not self._send_key(plus):
            self._send_key(Gdk.KEY_Escape)  # this keyboard has no simple +

    def _copy_selection(self):
        """Ctrl+Shift+C, which works in every mode."""
        buffer = self._view.get_buffer()
        bounds = buffer.get_selection_bounds()
        if self._block.active:
            self._copy(self._block.text())
            self._flash.show(self._block.ranges())
        elif bounds:
            # True: include hidden characters. It is the source that gets copied.
            self._copy(buffer.get_text(*bounds, True))
            self._flash.show_selection()

    def _paste_anywhere(self):
        """Ctrl+Shift+V, also while typing. A selection has p for this."""
        if not self._view.get_editable():
            self._refuse()
            return
        at_rest = self.ready and not (self._bar or self._block.active)
        if (self.inserting or at_rest) and not self._paste_image():
            self._view.emit("paste-clipboard")

    def _put_image(self, char):
        """p and P, if what they would paste is an image."""
        if char not in ("p", "P") or not self._paste_image:
            return False
        if self._bar or self._block.active:
            return False
        pending = self._pending
        newest = self._memory.paste_clipboard and not self._memory.block
        if pending != CLIPBOARD and (pending or not newest):
            return False
        if not self._paste_image(after=char == "p"):
            return False
        if pending:
            self._send_key(Gdk.KEY_Escape)
        return True

    def _copy(self, text):
        value = GObject.Value(str, text)
        content = Gdk.ContentProvider.new_for_value(value)
        self._view.get_clipboard().set_content(content)
        self._memory.paste_clipboard = True

    @property
    def _in_visual(self):
        bar = self._bar
        shows_mode = bool(bar) and bar[0] not in ":/?" and bar != REPLACE
        return shows_mode and self._view.get_overwrite()

    @property
    def _bar(self):
        return self._context.get_command_bar_text() or ""

    @property
    def _pending(self):
        return self._context.get_command_text() or ""

    def _send_key(self, keyval, ctrl=False):
        """Press a key in the built-in input, with Shift if it needs that."""
        held = Gdk.ModifierType.CONTROL_MASK if ctrl else Gdk.ModifierType(0)
        display = self._view.get_display()
        found, keys = display.map_keyval(keyval)
        for key in sorted(keys, key=lambda key: key.level) if found else ():
            if key.level in (0, 1):
                return self._context.filter_key(
                    True,
                    self._view.get_native().get_surface(),
                    display.get_default_seat().get_keyboard(),
                    0,
                    key.keycode,
                    held | Gdk.ModifierType(key.level),  # 1 is Shift
                    key.group,
                )
        return False

    def _on_notify(self, *_):
        if self._block.inserting and not self._bar:
            # Later, because vim is still busy leaving insert mode.
            GLib.idle_add(self._finish_block_insert, priority=GLib.PRIORITY_HIGH_IDLE)
        self._on_status()

    def _finish_block_insert(self):
        if self._block.inserting and not self._bar:
            self._block.finish_insert()
        return GLib.SOURCE_REMOVE

    def _follow_once(self):
        self._follow()
        return GLib.SOURCE_REMOVE

    def _run_command(self, command):
        if not self._on_execute(self._context, command):
            self._context.execute_command(command)
        self._on_status()

    def _on_execute(self, _context, command):
        if command == "gd":
            # Later, because vim is still busy with this key.
            GLib.idle_add(self._follow_once)
            return True
        # Other window keys arrive here too, without a colon.
        if not command.startswith(":"):
            return False
        name, _, argument = command[1:].partition(" ")
        if name in ("noh", "nohl", "nohlsearch"):
            self._search.clear()
            return True
        action = self._commands.get(name)
        if action is None:
            if SUBSTITUTE.match(command) and not self._view.get_editable():
                self._refuse()
                return True
            if SUBSTITUTE.match(command):
                # The built-in :s miscounts hidden text and would replace the wrong
                # characters. It runs right after this, so hide things again later.
                self._reveal(True)
                GLib.idle_add(self._after_substitute, priority=GLib.PRIORITY_HIGH_IDLE)
            return False
        action(argument.strip())
        return True

    def _after_substitute(self):
        # Look for something that never matches. Otherwise the built-in search keeps
        # its results, now without the hidden text, for the next :s with this pattern.
        self._context.execute_command(":s/(?!)//")
        self._reveal(False)
        return GLib.SOURCE_REMOVE


def _is_modifier(keyval):
    """Shift and friends, which come before the key they change."""
    return 0xFFE1 <= keyval <= 0xFFEE or 0xFE00 <= keyval <= 0xFE0F
