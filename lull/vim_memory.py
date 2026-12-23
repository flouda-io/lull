# SPDX-License-Identifier: GPL-3.0-or-later
"""What vim remembers for all notes together. The built-in vim does so too for the text
that was deleted last. Only vim.py and its parts use this, and search_tab.py for the
pattern and earlier searches. The window keeps what was typed in the vault's session."""

MOST = 200  # commands, and as many searches


class VimMemory:
    """on_typed is called after a new command or search."""

    def __init__(self, on_typed=lambda: None):
        self._on_typed = on_typed
        self.paste_clipboard = True  # or the text that was deleted last
        self.block = []  # the lines of the last block yank or delete
        self.commands = []  # typed after ":", for the arrows, the latest one last
        self.searches = []
        self.pattern = None  # the last search, for n and N
        self.backward = False

    def add_command(self, text):
        self._add(self.commands, text)

    def add_search(self, text):
        self._add(self.searches, text)

    def _add(self, texts, text):
        """Each only once, where it was used last."""
        texts[:] = [*(one for one in texts if one != text), text][-MOST:]
        self._on_typed()

    def change_vault(self, commands=(), searches=()):
        """Go on with what was typed in another vault. Copied text stays."""
        # The same lists, because others hold on to them.
        self.commands[:] = commands
        self.searches[:] = searches
        self.pattern = None
        self.backward = False
