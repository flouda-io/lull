# SPDX-License-Identifier: GPL-3.0-or-later
"""Every color Lull uses. All of them come from the user's GTK theme.

A theme can give Lull its own colors by defining these names in gtk.css, such as
    @define-color lull_h1 #fe8019;
Without them, Lull picks from the colors every libadwaita theme has.
"""

import tempfile
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from gi.repository import Adw, GtkSource, Pango

# Our name: the names to try after lull_<our name>.
FALLBACKS = {
    "background": ("view_bg_color", "window_bg_color"),
    "text": ("view_fg_color", "window_fg_color"),
    "accent": ("accent_color", "accent_bg_color"),
    "selection": ("view_fg_color", "window_fg_color"),  # drawn see-through
    "h1": ("accent_color", "accent_bg_color"),
    "h2": ("warning_color",),
    "h3": ("success_color",),
    "h4": ("error_color",),
    "h5": ("view_fg_color", "window_fg_color"),
    "h6": ("view_fg_color", "window_fg_color"),
    "link": ("success_color",),
    "target": ("accent_color", "accent_bg_color"),  # the address of a link
    "code": ("warning_color",),
    "bold": ("view_fg_color", "window_fg_color"),
    "bullet": ("view_fg_color", "window_fg_color"),
    # In the Files tab:
    "folder": ("warning_color",),
    "current": ("accent_color", "accent_bg_color"),
    "closed": ("view_fg_color", "window_fg_color"),  # dimmed, unless the theme has it
    # Callouts:
    "note": ("success_color",),
    "tip": ("accent_color", "accent_bg_color"),
    "important": ("accent_color", "accent_bg_color"),
    "warning": ("warning_color",),
    "caution": ("error_color",),
    # Inside code blocks:
    "keyword": ("error_color",),
    "string": ("accent_color", "accent_bg_color"),
    "function": ("success_color",),
    "type": ("warning_color",),
    "number": ("warning_color",),
}

# GtkSourceView's style names, and which of our colors they get.
CODE_STYLES = {
    "def:string": "string",
    "def:keyword": "keyword",
    "def:statement": "keyword",
    "def:preprocessor": "keyword",
    "def:function": "function",
    "def:identifier": "function",
    "def:type": "type",
    "def:special-char": "type",
    "def:constant": "number",
    "def:number": "number",
}

LANGUAGE_NAMES = {
    "bash": "sh",
    "zsh": "sh",
    "shell": "sh",
    "console": "sh",
    "py": "python3",
    "python": "python3",
    "yml": "yaml",
    "dockerfile": "docker",
    "javascript": "js",
    "ts": "typescript",
    "c++": "cpp",
    "rs": "rust",
}


class Looks(NamedTuple):
    colors: dict
    scheme: GtkSource.StyleScheme  # the same colors, for a GtkSource.Buffer
    matches: dict  # what a search match looks like, and the current one
    monospace: str
    highlight: Callable  # colors code, see CodeHighlighter


def read_looks(widget):
    """Everything that all notes and lists share. widget only gives access to it."""
    colors = theme_colors(widget)
    scheme = source_scheme(colors)
    matches = {
        "match": {"background_rgba": faded(colors["accent"], 0.25)},
        "current": {
            "foreground_rgba": colors["background"],
            "background_rgba": colors["accent"],
        },
    }
    font = Adw.StyleManager.get_default().get_monospace_font_name()
    family = Pango.FontDescription.from_string(font).get_family() or "Monospace"
    return Looks(colors, scheme, matches, family, CodeHighlighter(scheme).highlight)


def theme_colors(widget):
    # Deprecated in GTK 4.10 without a replacement for named colors.
    context = widget.get_style_context()
    has_closed, _ = context.lookup_color("lull_closed")
    colors = {}
    for name, fallbacks in FALLBACKS.items():
        colors[name] = widget.get_color()
        for candidate in (f"lull_{name}", *fallbacks):
            found, color = context.lookup_color(candidate)
            if found:
                colors[name] = color
                break
    if not has_closed:
        colors["closed"] = faded(colors["closed"], 0.6)
    return colors


def faded(color, alpha):
    result = color.copy()
    result.alpha = alpha
    return result


def _hex(red, green, blue):
    # libadwaita's own colors can be a bit more vivid than #rrggbb can say.
    parts = (min(max(part, 0), 1) for part in (red, green, blue))
    return "#" + "".join(f"{round(part * 255):02x}" for part in parts)


def to_hex(color):
    return _hex(color.red, color.green, color.blue)


def source_scheme(colors):
    """GtkSourceView only loads color schemes from files, so write one."""
    bg, text = colors["background"], colors["text"]
    comment = _hex(
        (bg.red + text.red) / 2, (bg.green + text.green) / 2, (bg.blue + text.blue) / 2
    )
    bg, text, accent = to_hex(bg), to_hex(text), to_hex(colors["accent"])
    code = "\n".join(
        f'  <style name="{style}" foreground="{to_hex(colors[name])}"/>'
        for style, name in CODE_STYLES.items()
    )
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<style-scheme id="lull" name="Lull" version="1.0">
  <style name="text" foreground="{text}" background="{bg}"/>
  <style name="cursor" foreground="{accent}"/>
  <style name="search-match" foreground="{bg}" background="{accent}"/>
  <style name="def:comment" foreground="{comment}"/>
{code}
</style-scheme>
"""
    with tempfile.TemporaryDirectory(prefix="lull-") as folder:
        Path(folder, "lull.xml").write_text(xml)
        manager = GtkSource.StyleSchemeManager.new()
        manager.set_search_path([folder])
        return manager.get_scheme("lull")


class CodeHighlighter:
    """Colors code with GtkSourceView's languages, in a buffer nobody sees."""

    def __init__(self, scheme):
        self._buffer = GtkSource.Buffer()
        self._buffer.set_style_scheme(scheme)
        self._buffer.set_highlight_matching_brackets(False)
        # Typing parses the whole note again, but most code stays the same.
        self.highlight = lru_cache(maxsize=256)(self._highlight)

    def _highlight(self, name, code):
        name = name.lower()
        language = GtkSource.LanguageManager.get_default().get_language(
            LANGUAGE_NAMES.get(name, name)
        )
        if language is None:
            return ()
        self._buffer.set_language(language)
        self._buffer.set_text(code)
        self._buffer.ensure_highlight(*self._buffer.get_bounds())

        parts = []
        here = self._buffer.get_start_iter()
        while not here.is_end():
            there = here.copy()
            there.forward_to_tag_toggle(None)
            for tag in reversed(here.get_tags()):
                if tag.get_property("foreground-set"):
                    color = to_hex(tag.get_property("foreground-rgba"))
                    parts.append((here.get_offset(), there.get_offset(), color))
                    break
            here = there
        return tuple(parts)
