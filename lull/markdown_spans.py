# SPDX-License-Identifier: GPL-3.0-or-later
"""Turns markdown text into styled spans, line by line. Knows nothing about GTK."""

import re
from typing import NamedTuple

from lull.addresses import find_addresses
from lull.treesitter import Grammar, Point, node_range, range_without_children

DEEPEST_QUOTE = 4
TASKS = {"todo", "done", "dropped"}  # - [ ], - [x] and - [-]
_DROPPED = re.compile(rb"[ \t]+(\[-\])[ \t]")
# The first line of a callout, such as > [!note]- My title
_CALLOUT = re.compile(r"\s*>\s*\[!([\w-]+)\][+-]?\s*")
# The kinds GitHub has, and the names Obsidian also knows them by.
CALLOUTS = {
    "note": ("info", "abstract", "summary", "tldr", "todo", "example", "quote", "cite"),
    "tip": ("hint", "success", "check", "done"),
    "important": (),
    "warning": ("attention", "question", "help", "faq"),
    "caution": ("failure", "fail", "missing", "danger", "error", "bug"),
}
_CALLOUT_KINDS = {
    name: kind for kind, others in CALLOUTS.items() for name in (kind, *others)
}


class Span(NamedTuple):
    # "mark" is syntax that may be hidden. "pipe" is what separates table cells.
    # "fence" is a ``` alone on its line.
    # "bullet", "rule", "renumbered" and TASKS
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


class Row(NamedTuple):
    """One line of a table."""

    lines_up: int  # to the table's first line
    start: int
    cells: tuple[tuple[int, int], ...]  # without the spaces around them
    aligns: tuple[str, ...]  # of each column, only on the | --- | line


class Image(NamedTuple):
    """An image that has its line for itself."""

    start: int
    end: int
    target: str


class Address(NamedTuple):
    """Where the address of a link or an image is written, with any <> around it."""

    start: int
    end: int
    target: str
    image: bool


class Line(NamedTuple):
    text: str
    spans: tuple[Span, ...]
    links: tuple[Link, ...]
    guides: tuple[Guide, ...]
    item: Item | None
    number: str | None  # the right number for this item, if the text has another
    table: Row | None
    bars: tuple[str, ...]  # the color of each quote around this line, outermost first
    image: Image | None = None
    addresses: tuple[Address, ...] = ()  # in the order they are written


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
    (setext_heading (setext_h1_underline) @underline) @h1
    (setext_heading (setext_h2_underline) @underline) @h2
    (fenced_code_block) @code_block
    (fenced_code_block_delimiter) @fence
    (info_string) @dim
    (fenced_code_block
      (info_string (language) @language)
      (code_fence_content) @content)
    (indented_code_block) @code_block
    (pipe_table) @table
    (pipe_table_header) @table_head
    (pipe_table_row) @table_row
    (pipe_table_delimiter_row) @table_rule
    (pipe_table_cell) @cell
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
    (image (link_destination) @image_target) @image
    """,
)

# An address in one of these is part of it, not a link of its own.
_NO_ADDRESSES = {"code", "link", "target_link", "autolink", "dim"}

# ![](plan.md) is a note, not an image. It shows as a link.
_NOTE = re.compile(r"[^#]*\.md(#.*)?", re.IGNORECASE)

# These style whole lines, from the first column through the line break.
_WHOLE_LINES = {"code_block", "quote"}


def parse(text, highlight, cache=None):
    """highlight(language, code) gives (start, end, "#rrggbb") for parts of code. cache is
    a dict that makes parsing nearly the same text again faster: give the same one each
    time, empty at first. It only keeps what the last text needed."""
    known, used = {} if cache is None else cache, {}
    source = text.encode()
    raw_lines = source.split(b"\n")
    if raw_lines[-1]:
        source += b"\n"  # or a ``` on the last line would not end the code
    spans = [[] for _ in raw_lines]
    links = [[] for _ in raw_lines]
    guides = [[] for _ in raw_lines]
    items = [None for _ in raw_lines]
    numbers = [None for _ in raw_lines]
    ordered = {}  # the markers of each numbered list
    rows = [None for _ in raw_lines]
    images = [None for _ in raw_lines]
    addresses = [[] for _ in raw_lines]
    bars = [[] for _ in raw_lines]
    tables = []  # the first and last line of each table
    row_starts = {}  # where a table row starts, in bytes
    cells = {}  # the cells of a table row, in bytes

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
            elif kind == "fence" and raw[last:].strip():
                # Only the language stays in sight.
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

    def add_address(node, image):
        start, end = node_range(node).start_point, node_range(node).end_point
        if start.row == end.row:
            place = characters(start.row, start.column), characters(end.row, end.column)
            addresses[start.row].append(Address(*place, node_text(node), image))

    def add_image(where, target):
        row = where.start_point.row
        first, last = where.start_point.column, where.end_point.column
        if row != where.end_point.row:
            return
        raw = raw_lines[row]
        if not raw[:first].strip(b" \t>") and not raw[last:].strip():
            images[row] = Image(characters(row, first), characters(row, last), target)

    def add_shown_note(image, address):
        """Style ![text](plan.md) as a link. Without a text, its address shows."""
        row, first = image.start_point.row, image.start_point.column
        last = image.end_point.column
        begin, end = address.start_point.column, address.end_point.column
        label = first + 2, raw_lines[row].rindex(b"](", first, begin)
        if label[0] < label[1]:
            add("target", Point(row, label[1] + 1), Point(row, last))
        else:
            label = begin, end
            if raw_lines[row][begin:end].startswith(b"<"):
                label = begin + 1, end - 1
        add("mark", Point(row, first), Point(row, label[0]))
        add("mark", Point(row, label[1]), Point(row, last))
        add("link_text", Point(row, label[0]), Point(row, label[1]))
        text = raw_lines[row][label[0] : label[1]].decode()
        target = raw_lines[row][begin:end].decode().strip("<>")
        add_link(image, target, text)

    def add_inline(ranges):
        """Style what is in the text of a block, or do again what that gave last time."""
        top, bottom = ranges[0].start_point.row, ranges[-1].end_point.row
        rows_here = range(top, min(bottom + 1, len(raw_lines)))
        # Whole lines, because what is around the ranges matters too, such as for an
        # image that has to be alone on its line. Only the rows may differ.
        key = (
            b"\n".join(raw_lines[top : bottom + 1]),
            tuple(
                (
                    part.start_point.row - top,
                    part.start_point.column,
                    part.end_point.row - top,
                    part.end_point.column,
                )
                for part in ranges
            ),
        )
        found = used.get(key) or known.get(key)
        if found is None:
            before = [
                (len(spans[row]), len(links[row]), len(addresses[row]), images[row])
                for row in rows_here
            ]
            find_inline(ranges)
            found = tuple(
                (
                    spans[row][old_spans:],
                    links[row][old_links:],
                    addresses[row][old_addresses:],
                    images[row] if images[row] is not old_image else None,
                )
                for row, (old_spans, old_links, old_addresses, old_image) in zip(
                    rows_here, before, strict=True
                )
            )
        else:
            for row, (its_spans, its_links, its_addresses, image) in zip(
                rows_here, found, strict=True
            ):
                spans[row] += its_spans
                links[row] += its_links
                addresses[row] += its_addresses
                images[row] = image or images[row]
        used[key] = found

    def find_inline(ranges):
        styles, taken = [], []  # taken is where no address can start
        notes = set()  # where a ![](plan.md) starts
        # The nodes are gone after this loop, so keep only where they are.
        for found in _INLINE.matches(source, ranges):
            for name, node in found.items():
                where = node_range(node)
                if name in _NO_ADDRESSES:
                    taken.append((where.start_point, where.end_point))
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
                add_address(found["target"], image=False)
            elif "image" in found:
                where, target = node_range(found["image"]), found["image_target"]
                start = where.start_point
                one_line = start.row == where.end_point.row
                is_note = one_line and _NOTE.fullmatch(node_text(target))
                if is_note:
                    notes.add((start.row, start.column))
                    add_shown_note(where, node_range(target))
                else:
                    add_image(where, node_text(target))
                add_address(target, image=not is_note)
            elif "autolink" in found:
                where = node_range(found["autolink"])
                add("link_text", where.start_point, where.end_point)
                add_link(where, node_text(found["autolink"]), "")
            else:
                for name, node in found.items():
                    where = node_range(node)
                    styles.append((name, where.start_point, where.end_point))
        plain = add_addresses(ranges, taken)
        for name, start, end in styles:
            if name == "dim" and (start.row, start.column) in notes:
                continue
            # A _ or * in an address is part of it, and does not make text italic.
            if not within(start, plain):
                add(name, start, end)

    def add_addresses(ranges, taken):
        """Style plain addresses as links, and return where they are."""
        plain = []
        for part in ranges:
            for row, first, last in pieces(part.start_point, part.end_point):
                for start, end in find_addresses(raw_lines[row], first, last):
                    where = Point(row, start), Point(row, end)
                    if within(where[0], taken):
                        continue
                    plain.append(where)
                    add("link_text", *where)
                    target = raw_lines[row][start:end].decode()
                    if target[:4].lower() == "www.":
                        target = f"http://{target}"
                    links[row].append(
                        Link(characters(row, start), characters(row, end), target, "")
                    )
        return plain

    def within(point, places):
        point = point.row, point.column
        return any(
            (start.row, start.column) <= point < (end.row, end.column)
            for start, end in places
        )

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

    def add_bar(where):
        """Color a quote's bar, and style its title if it is a callout."""
        top = where.start_point.row
        text = raw_lines[top].decode()
        found = _CALLOUT.match(text, characters(top, where.start_point.column))
        color = "accent"
        if found:
            color = _CALLOUT_KINDS.get(found[1].lower(), "note")
            start, end = found.span(1)
            if text[found.end() :].strip():
                # It has its own title, so the kind only shows in the color.
                title, hidden = (found.end(), len(text)), [(start - 2, found.end())]
            else:
                title, hidden = (start, end), [(start - 2, start), (end, len(text))]
            spans[top].append(Span(f"callout_{color}", *title))
            spans[top].extend(Span("mark", *part) for part in hidden)
        for row, _, last in pieces(where.start_point, where.end_point):
            if row == top or row < where.end_point.row or last > 0:
                bars[row].append(color)

    def add_table(top, bottom):
        for row in range(top, min(bottom + 1, len(raw_lines))):
            if row not in row_starts:
                continue
            text = raw_lines[row].decode()
            start = characters(row, row_starts[row])
            if row not in cells:
                # The | --- | line becomes a rule: one character is enough for it.
                rows[row] = Row(row - top, start, (), _aligns(text[start:]))
                spans[row].append(Span("rule", start, start + 1))
                spans[row].append(Span("mark", start + 1, len(text)))
                continue
            contents = []
            for first, last in sorted(cells[row]):
                first, last = characters(row, first), characters(row, last)
                content = text[first:last].strip()
                if content:
                    first += text[first:last].index(content)
                contents.append((first, first + len(content)))
            rows[row] = Row(row - top, start, tuple(contents), ())
            position = start
            for first, last in contents:
                if position < first:
                    spans[row].append(Span("pipe", position, first))
                position = last
            if position < len(text):
                spans[row].append(Span("mark", position, len(text)))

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
        if "cell" in found:
            where = node_range(found["cell"])
            row, first = where.start_point.row, where.start_point.column
            cells.setdefault(row, []).append((first, where.end_point.column))
            if source[where.start_byte : where.end_byte].strip():
                add_inline([where])
            continue
        if "table" in found:
            where = node_range(found["table"])
            tables.append((where.start_point.row, where.end_point.row))
        for name in ("table_head", "table_row", "table_rule"):
            if name in found:
                start = node_range(found[name]).start_point
                row_starts[start.row] = start.column
        if "underline" in found:
            if len(node_text(found["underline"]).strip()) < 2:
                continue  # a lone - is much more likely the start of a list
            found["dim"] = found.pop("underline")
        if "quote" in found:
            add_bar(node_range(found["quote"]))
        if "nested" in found:
            add_guides(node_range(found["parent"]), node_range(found["nested"]))
            continue
        for name, node in found.items():
            if name in ("table_row", "table_rule"):
                continue  # add_table styles these
            if name == "inline":
                ranges = range_without_children(node)
                if ranges:
                    add_inline(ranges)
            else:
                where = node_range(node)
                add(name, where.start_point, where.end_point)

    for top, bottom in tables:
        add_table(top, bottom)
    for markers in ordered.values():
        correct_numbers(markers)
    if cache is not None:
        cache.clear()
        cache.update(used)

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
                rows[row],
                tuple(bars[row]),
                images[row],
                tuple(sorted(addresses[row])),
            )
        )
    return result


def _aligns(rule):
    """What a line such as |:---|:---:|---:| says about each column."""
    names = {(True, True): "center", (False, True): "right"}
    columns = [column.strip() for column in rule.strip().strip("|").split("|")]
    return tuple(
        names.get((column.startswith(":"), column.endswith(":")), "left")
        for column in columns
    )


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
