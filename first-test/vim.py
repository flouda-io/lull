# SPDX-License-Identifier: GPL-3.0-or-later
"""The only way into vim, so it can be extended or replaced in one place."""

import re

from gi.repository import Gdk, GLib, GObject, Gtk, GtkSource

from key_sequence import KeySequence
from search import Search
from vim_block import VisualBlock

# Keys that fill vim's own register, so p stops pasting the last block.
YANKING = set("ydcxsYDCXS")
# Keys that start a change, which . would then repeat.
CHANGING = set("dcxspDCXSPiIaAoOrRJ~<>=g")
CLIPBOARD = '"+'  # typed before a key such as y, it means the system clipboard
# :s with any range, such as :s/a/b/ or :%s#a#b#g.
SUBSTITUTE = re.compile(r":.*?s[^\w\s]")
# The name of replace mode, in the language GtkSourceView shows it in.
REPLACE = GLib.dgettext("gtksourceview-5", "-- REPLACE --")


class Vim:
    """GtkSourceView's vim input, plus visual block and our own ":" commands.

    commands maps a name such as "w" to a function taking the argument text.
    Commands we don't know go on to the built-in ones (:s, :42, :noh...).
    colors has the looks of a "block", a "match" and the "current" match.
    set_raw_anchor is told where a block starts, so its lines can be shown raw.
    follow and back open links. They return False when there is nothing to do.
    reveal(True) must show all hidden text until reveal(False).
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
    ):
        self._view = view
        self._commands = commands
        self._on_status = on_status
        self._follow = follow
        self._back = back
        self._reveal = reveal
        # Yanks go to the clipboard, deleted text stays here. p pastes the newest.
        self._paste_clipboard = True
        self._repeat_pastes = False  # would . paste the clipboard?
        self._keys = KeySequence()
        self._context = GtkSource.VimIMContext.new()
        self._search = Search(view, colors, self._go_to, on_status)
        self._block = VisualBlock(view, self._send_key, set_raw_anchor, colors["block"])

        keys = Gtk.EventControllerKey.new()
        keys.set_im_context(self._context)
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        view.add_controller(keys)
        self._context.set_client_widget(view)

        self._context.connect("execute-command", self._on_execute)
        self._context.connect("notify::command-bar-text", self._on_notify)
        self._context.connect("notify::command-text", self._on_notify)

    @property
    def status(self):
        """The mode or the ":" line being typed, then any half-typed command."""
        if self._search.typing:
            return self._search.status
        bar = self._bar
        if not bar:
            bar = "visual block" if self._block.active else "normal"
        elif bar.startswith("-- "):
            bar = bar.strip("- ").lower()
        pending = self._pending.replace(CLIPBOARD, "")
        return f"{bar}   {pending}" if pending else bar

    def handle_key(self, keyval, state):
        """Must see every key first. True means the key is used up."""
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        code = Gdk.keyval_to_unicode(keyval)
        char = chr(code) if code else ""
        if self._search.typing:
            if char or keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
                self._search.type(keyval, char, ctrl)
            return True

        self._finish_block_insert()
        other = Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK
        if state & other:
            return False
        if ctrl and char == "C":
            self._copy_selection()
            return True
        if self._block.active or (self._bar and not self._in_visual):
            self._keys.reset()
        elif self._keys.feed(char, ctrl, self._in_visual):
            return False  # vim is waiting for exactly this key
        if char and not ctrl:
            self._choose_register(char)
        if self._handle_search(keyval, char, ctrl):
            return True

        if self._bar:
            return False  # insert, visual, or a ":" line being typed
        if self._block.active:
            yanks = char == "y" and not ctrl and not self._block.waiting
            used = self._block.handle(keyval, char, ctrl)
            if yanks:
                self._copy("\n".join(self._block.register))
            self._on_status()
            return used
        if self._pending:
            return False
        if ctrl:
            if char == "v":
                self._block.start()
                self._on_status()
                return True
            return char == "o" and self._back()
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            return self._follow()
        if char in ("p", "P") and self._block.register:
            self._block.paste(after=char == "p")
            return True
        return False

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

    # --- the clipboard

    def _choose_register(self, char):
        """Type "+ before a y, and before a p that should paste the clipboard."""
        visual, pending = self._in_visual, self._pending
        if (self._bar and not visual) or self._block.active:
            return
        if pending and not pending.isdigit():
            return  # the second key of something like dy, or after "a
        if char in YANKING:
            self._block.register = []
            self._paste_clipboard = char in "yY"

        yanks = char == "y" or (char == "Y" and not visual)
        pastes = char == "p" or (char == "P" and not visual)
        pastes = pastes and self._paste_clipboard and not self._block.register
        if char in CHANGING or pastes:
            self._repeat_pastes = pastes
        if yanks or pastes or (char == "." and self._repeat_pastes and not visual):
            self._type_clipboard()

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
        elif bounds:
            # True: include hidden characters. It is the source that gets copied.
            self._copy(buffer.get_text(*bounds, True))

    def _copy(self, text):
        value = GObject.Value(str, text)
        content = Gdk.ContentProvider.new_for_value(value)
        self._view.get_clipboard().set_content(content)
        self._paste_clipboard = True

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

    def _send_key(self, keyval):
        """Press a key in the built-in input, with Shift if it needs that."""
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
                    Gdk.ModifierType(key.level),  # 1 is Shift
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
