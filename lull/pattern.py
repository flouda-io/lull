# SPDX-License-Identifier: GPL-3.0-or-later
"""What a typed search means, in a note, in the panel's lists and in the vault."""

import re


def compile_pattern(typed):
    """Capital letters only count if one was typed. As in vim, \\C anywhere makes them
    count and \\c doesn't. A half-typed pattern such as "foo(" is searched for as plain
    text. None is for nothing to look for."""
    wishes = []

    def take_wish(escaped):
        if escaped[0] not in (r"\c", r"\C"):
            return escaped[0]
        wishes.append(escaped[0])
        return ""

    typed = re.sub(r"\\.", take_wish, typed, flags=re.DOTALL)
    if not typed:
        return None
    if wishes:
        exact = wishes[-1] == r"\C"
    else:
        # Not the ones in \W or (?P<name>.
        letters = re.sub(r"\\.|\(\?P", "", typed, flags=re.DOTALL)
        exact = letters != letters.lower()
    flags = re.MULTILINE if exact else re.MULTILINE | re.IGNORECASE
    try:
        return re.compile(typed, flags)
    except re.error:
        return re.compile(re.escape(typed), flags)
