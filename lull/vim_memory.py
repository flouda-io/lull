# SPDX-License-Identifier: GPL-3.0-or-later
"""What vim remembers for all notes together. The built-in vim does so too for the text
that was deleted last. Only vim.py and its parts use this."""


class VimMemory:
    def __init__(self):
        self.paste_clipboard = True  # or the text that was deleted last
        self.block = []  # the lines of the last block yank or delete
        self.commands = []  # typed after ":", for the arrows
        self.searches = []
        self.pattern = None  # the last search, for n and N
        self.backward = False
