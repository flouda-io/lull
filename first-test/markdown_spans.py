# SPDX-License-Identifier: GPL-3.0-or-later
"""Turns markdown text into styled spans, line by line. Knows nothing about GTK."""

import re
from typing import NamedTuple

from treesitter import Grammar, Point, node_range, range_without_children

DEEPEST_QUOTE = 4
TASKS = {"todo", "done", "dropped"}  # - [ ], - [x] and - [-]
_DROPPED = re.compile(rb"[ \t]+(\[-\])[ \t]")


class Span(NamedTuple):
    # "mark" is syntax that may be hidden. "bullet", "rule", "renumbered" and TASKS
    # are syntax that may be replaced by a drawing. "#rrggbb" is code in that color.
    # The rest are styles.
    kind: str
    start: int  # in characters from the start of the line
    end: int


class Link(NamedTuple):
    start: int
    end: int
    target: str
    text: str  # what the reader sees, or "" for a bare address


class Guide(NamedTuple):
    """A nested list belongs to the sign this many lines up, at this column."""

    lines_up: int
    column: int


class Item(NamedTuple):
    """Where a list item's sign (such as - or 12.) and its text start."""

    sign: int
    sign_end: int
    text: int


class Line(NamedTuple):
    text: str
    spans: tuple[Span, ...]
    links: tuple[Link, ...]
    guides: tuple[Guide, ...]
    item: Item | None
    number: str | None  # the right number for this item, if the text has another


_BLOCKS = Grammar(
    "libtree-sitter-markdown.so",
    "tree_sitter_markdown",
    """
    (atx_heading (atx_h1_marker) @heading_mark) @h1
    (atx_heading (atx_h2_marker) @heading_mark) @h2
    (atx_heading (atx_h3_marker) @heading_mark) @h3
    (atx_heading (atx_h4_marker) @heading_mark) @h4
    (atx_heading (atx_h5_marker) @heading_mark) @h5
    (atx_heading (atx_h6_marker) @heading_mark) @h6
    (setext_heading (setext_h1_underline) @dim) @h1
    (setext_heading (setext_h2_underline) @dim) @h2
    (fenced_code_block) @code_block
    (fenced_code_block_delimiter) @dim
    (info_string) @dim
    (fenced_code_block
      (info_string (language) @language)
      (code_fence_content) @content)
    (indented_code_block) @code_block
    (pipe_table) @table
    (thematic_break) @rule
    [
      (list_marker_minus)
      (list_marker_plus)
      (list_marker_star)
    ] @bullet
    [
      (list_marker_dot)
      (list_marker_parenthesis)
    ] @number
    (list_item
      [
        (list_marker_minus)
        (list_marker_plus)
        (list_marker_star)
        (list_marker_dot)
        (list_marker_parenthesis)
      ] @parent
      (list) @nested)
    (list
      (list_item
        [
          (list_marker_dot)
          (list_marker_parenthesis)
        ] @marker)) @ordered
    (task_list_marker_unchecked) @todo
    (task_list_marker_checked) @done
    (block_quote) @quote
    (block_quote_marker) @quote_mark
    (block_continuation) @quote_mark
    (inline) @inline
    """,
)

_INLINE = Grammar(
    "libtree-sitter-markdown-inline.so",
    "tree_sitter_markdown_inline",
    """
    (strong_emphasis) @bold
    (emphasis) @italic
    (strikethrough) @strike
    (code_span) @code
    (emphasis_delimiter) @mark
    (code_span_delimiter) @mark
    (inline_link (link_text) @link_text) @link
    (inline_link (link_destination) @target) @target_link
    (uri_autolink) @autolink
    (image) @dim
    """,
)

# These style whole lines, from the first column through the line break.
_WHOLE_LINES = {"code_block", "quote"}


def parse(text, highlight):
    """highlight(language, code) gives (start, end, "#rrggbb") for parts of code."""
    source = text.encode()
    raw_lines = source.split(b"\n")
    spans = [[] for _ in raw_lines]
    links = [[] for _ in raw_lines]
    guides = [[] for _ in raw_lines]
    items = [None for _ in raw_lines]
    numbers = [None for _ in raw_lines]
    ordered = {}  # the markers of each numbered list

    def pieces(start, end):
        """Split a range into (row, first byte, last byte) for each line."""
        for row in range(start.row, min(end.row, len(raw_lines) - 1) + 1):
            first = start.column if row == start.row else 0
            last = end.column if row == end.row else len(raw_lines[row])
            yield row, first, last

    def characters(row, column):
        return len(raw_lines[row][:column].decode())

    def sign_column(row, first):
        """Where a list sign itself starts, in bytes, after any spaces."""
        raw = raw_lines[row]
        while raw[first : first + 1] in (b" ", b"\t"):
            first += 1
        return first

    def add_guides(parent, nested):
        top = parent.start_point.row
        column = characters(top, sign_column(top, parent.start_point.column))
        for row, first, last in pieces(nested.start_point, nested.end_point):
            if last > 0 or row < nested.end_point.row:
                guides[row].append(Guide(row - top, column))

    def add(kind, start, end):
        for row, first, last in pieces(start, end):
            raw = raw_lines[row]
            shown_as = kind
            if kind in _WHOLE_LINES:
                if row > start.row and row == end.row and last == 0:
                    continue  # the range only touches this line's start
                spans[row].append(Span(kind, 0, len(raw.decode()) + 1))
                continue
            if kind == "heading_mark":
                # The space after the # is part of the syntax too.
                while raw[last : last + 1] in (b" ", b"\t"):
                    last += 1
                shown_as = "mark"
            elif kind == "quote_mark":
                if b">" not in raw[first:last]:
                    continue  # only a list's indentation
                shown_as = "mark"
            elif kind in ("bullet", "number"):
                first = sign_column(row, first)
                last = first + len(raw[first:last].rstrip())
                items[row] = items[row] or Item(
                    characters(row, first),
                    characters(row, last),
                    characters(row, sign_column(row, last)),
                )
                dropped = _DROPPED.match(raw, last)
                if dropped:
                    # Not standard markdown, so tree-sitter doesn't know it.
                    begin, end_of = dropped.span(1)
                    spans[row].append(
                        Span("dropped", characters(row, begin), characters(row, end_of))
                    )
            if first < last:
                spans[row].append(
                    Span(shown_as, characters(row, first), characters(row, last))
                )

    def add_link(where, target, label):
        for row, first, last in pieces(where.start_point, where.end_point):
            links[row].append(
                Link(characters(row, first), characters(row, last), target, label)
            )

    def add_inline(ranges):
        for found in _INLINE.matches(source, ranges):
            if "link" in found:
                # Everything around the link's text is syntax: [ and ](url)
                link = node_range(found["link"])
                label = node_range(found["link_text"])
                add("mark", link.start_point, label.start_point)
                add("mark", label.end_point, link.end_point)
                add("link_text", label.start_point, label.end_point)
                add(
                    "target",
                    Point(label.end_point.row, label.end_point.column + 1),
                    link.end_point,
                )
            elif "target_link" in found:
                node = found["target_link"]
                label = node_text(node).rpartition("](")[0].removeprefix("[")
                add_link(node_range(node), node_text(found["target"]), label)
            elif "autolink" in found:
                where = node_range(found["autolink"])
                add("link_text", where.start_point, where.end_point)
                add_link(where, node_text(found["autolink"]), "")
            else:
                for name, node in found.items():
                    where = node_range(node)
                    add(name, where.start_point, where.end_point)

    def node_text(node):
        where = node_range(node)
        return source[where.start_byte : where.end_byte].decode().strip("<>")

    def add_code_colors(language, content):
        # Inside a quote, each line's "> " is left out of the code.
        parts = range_without_children(content)
        if not parts:
            return
        code = b"".join(source[part.start_byte : part.end_byte] for part in parts)
        first_row = parts[0].start_point.row
        indents = {
            part.start_point.row: characters(
                part.start_point.row, part.start_point.column
            )
            for part in reversed(parts)
        }
        code_lines = code.decode().split("\n")
        starts = [0]
        for line in code_lines:
            starts.append(starts[-1] + len(line) + 1)

        row = 0
        for start, end, color in highlight(language, code.decode()):
            while starts[row + 1] <= start:
                row += 1
            at = row
            while at < len(code_lines) and starts[at] < end:
                line_end = starts[at] + len(code_lines[at])
                first, last = max(start, starts[at]), min(end, line_end)
                if first < last:
                    shift = indents.get(first_row + at, 0) - starts[at]
                    spans[first_row + at].append(
                        Span(color, first + shift, last + shift)
                    )
                at += 1

    def correct_numbers(markers):
        """Markdown counts up from a list's first number, whatever the others say."""
        first = None
        for count, (row, column) in enumerate(sorted(markers)):
            start = characters(row, sign_column(row, column))
            item = items[row]
            if item is None or item.sign != start:
                return  # a list that starts inside another item's line
            written = raw_lines[row].decode()[item.sign : item.sign_end]
            if first is None:
                first = int(written[:-1])
            right = f"{first + count}{written[-1]}"
            if right != written:
                numbers[row] = right
                spans[row].append(Span("renumbered", item.sign, item.sign_end))

    for found in _BLOCKS.matches(source):
        if "language" in found:
            add_code_colors(node_text(found["language"]), found["content"])
            continue
        if "ordered" in found:
            where = node_range(found["ordered"])
            markers = ordered.setdefault((where.start_byte, where.end_byte), [])
            sign = node_range(found["marker"]).start_point
            markers.append((sign.row, sign.column))
            continue
        if "nested" in found:
            add_guides(node_range(found["parent"]), node_range(found["nested"]))
            continue
        for name, node in found.items():
            if name == "inline":
                ranges = range_without_children(node)
                if ranges:
                    add_inline(ranges)
            else:
                where = node_range(node)
                add(name, where.start_point, where.end_point)

    for markers in ordered.values():
        correct_numbers(markers)

    result = []
    for row, raw in enumerate(raw_lines):
        text_here = raw.decode()
        result.append(
            Line(
                text_here,
                _tidy(spans[row], text_here),
                tuple(sorted(set(links[row]))),
                tuple(sorted(guides[row])),
                items[row],
                numbers[row],
            )
        )
    return result


def _tidy(spans, text):
    """Turn nested quotes into one span, and a task's bullet into its checkbox."""
    depth = sum(span.kind == "quote" for span in spans)
    task = next((span for span in spans if span.kind in TASKS), None)
    has_bullet = any(span.kind == "bullet" for span in spans)
    result = []
    for span in spans:
        if span.kind == "quote":
            if depth:
                name = f"quote{min(depth, DEEPEST_QUOTE)}"
                result.append(Span(name, span.start, span.end))
                depth = 0
        elif span.kind == "bullet" and task:
            result.append(Span(task.kind, span.start, span.end))
        elif span is task and has_bullet:
            # Hide the [ ] with its space: the box is drawn where the bullet was.
            space = text[span.end : span.end + 1] in (" ", "\t")
            result.append(Span("mark", span.start, span.end + space))
        else:
            result.append(span)
    return tuple(result)
