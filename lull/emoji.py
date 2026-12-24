# SPDX-License-Identifier: GPL-3.0-or-later
"""Suggests emoji after a colon, such as :tada or :sweat_smile. Their names come with
GTK, so Lull needs no list of its own."""

import re
from functools import lru_cache
from typing import NamedTuple

from gi.repository import Gio, GLib

from lull.suggestions import Source, Suggestion

# At the start of a word, and at least two letters, or every colon would open the list.
TYPED = re.compile(r"(?<![^\s(\[{|>*_~\"'])(?P<typed>:[A-Za-z+][\w+-]+:?)$")
NOTHING = re.compile("")
_WORD = re.compile(r"[\w+]+")
_DATA = "/org/gtk/libgtk/emoji/en.data"
_SHAPE = "a(aussasasu)"  # the characters, the name and keywords twice, and the group
_SKIN_COLORS = range(0x1F3FB, 0x1F400)


class Emoji(NamedTuple):
    sign: str
    name: str
    in_name: frozenset[str]  # its words
    keywords: frozenset[str]


def emoji_source(in_code):
    """in_code tells if the cursor is in code, where a colon is only a colon."""

    def find(place):
        if in_code():
            return []
        found = find_emoji(all_emoji(), place["typed"])
        return [Suggestion(f"{one.sign}  {one.name}", one.sign) for one in found]

    return Source(TYPED, NOTHING, "", find, matched=True)


def find_emoji(emoji, typed):
    """Those that have every word of what was typed, the closest first."""
    words = [word for word in re.split(r"[:_-]+", typed.lower()) if word]
    if not words:
        return []
    ranked = []
    for one in emoji:
        if " ".join(words) == one.name.lower():
            rank = 0
        elif one.in_name.issuperset(words):
            rank = 1
        elif _all_start(words, one.in_name):
            rank = 2
        elif (known := one.in_name | one.keywords).issuperset(words):
            rank = 3
        elif _all_start(words, known):
            rank = 4
        else:
            continue
        ranked.append((rank, len(one.in_name), one))
    ranked.sort(key=lambda found: found[:2])  # equal ones stay in the given order
    return [one for *_, one in ranked]


def _all_start(typed, words):
    return all(any(word.startswith(part) for word in words) for part in typed)


def _sign(codes):
    """The list has the lightest skin color where any could go, and a 0 where the sign
    would be a plain one without U+FE0F, which asks for the colorful one."""
    return "".join(chr(code or 0xFE0F) for code in codes if code not in _SKIN_COLORS)


@lru_cache(maxsize=1)
def all_emoji():
    """Read when the first one is typed. Without GTK's list there are none."""
    try:
        data = Gio.resources_lookup_data(_DATA, Gio.ResourceLookupFlags.NONE)
    except GLib.Error:
        return []
    found = GLib.Variant.new_from_bytes(GLib.VariantType.new(_SHAPE), data, True)
    return [
        make_emoji(_sign(codes), name, keywords)
        for codes, name, _, keywords, *_ in found.unpack()
    ]


def make_emoji(sign, name, keywords):
    words = _WORD.findall(" ".join(keywords).lower())
    return Emoji(sign, name, frozenset(_WORD.findall(name.lower())), frozenset(words))
