# SPDX-License-Identifier: GPL-3.0-or-later
"""The few tree-sitter calls Lull needs, straight from the system C library.

Mirrors /usr/include/tree_sitter/api.h. Nothing here knows about markdown.
"""

import ctypes
from ctypes import POINTER, byref, c_bool, c_char_p, c_uint16, c_uint32, c_void_p


class Point(ctypes.Structure):
    _fields_ = [("row", c_uint32), ("column", c_uint32)]


class Range(ctypes.Structure):
    _fields_ = [
        ("start_point", Point),
        ("end_point", Point),
        ("start_byte", c_uint32),
        ("end_byte", c_uint32),
    ]


class Node(ctypes.Structure):
    _fields_ = [("context", c_uint32 * 4), ("id", c_void_p), ("tree", c_void_p)]


class _Capture(ctypes.Structure):
    _fields_ = [("node", Node), ("index", c_uint32)]


class _Match(ctypes.Structure):
    _fields_ = [
        ("id", c_uint32),
        ("pattern_index", c_uint16),
        ("capture_count", c_uint16),
        ("captures", POINTER(_Capture)),
    ]


_lib = ctypes.CDLL("libtree-sitter.so")


def _bind(name, result, *arguments):
    function = getattr(_lib, name)
    function.restype = result
    function.argtypes = arguments
    return function


_parser_new = _bind("ts_parser_new", c_void_p)
_parser_set_language = _bind("ts_parser_set_language", c_bool, c_void_p, c_void_p)
_parser_set_ranges = _bind(
    "ts_parser_set_included_ranges", c_bool, c_void_p, POINTER(Range), c_uint32
)
_parser_parse = _bind(
    "ts_parser_parse_string", c_void_p, c_void_p, c_void_p, c_char_p, c_uint32
)
_tree_delete = _bind("ts_tree_delete", None, c_void_p)
_tree_root = _bind("ts_tree_root_node", Node, c_void_p)
_node_start_byte = _bind("ts_node_start_byte", c_uint32, Node)
_node_end_byte = _bind("ts_node_end_byte", c_uint32, Node)
_node_start_point = _bind("ts_node_start_point", Point, Node)
_node_end_point = _bind("ts_node_end_point", Point, Node)
_node_child_count = _bind("ts_node_named_child_count", c_uint32, Node)
_node_child = _bind("ts_node_named_child", Node, Node, c_uint32)
_query_new = _bind(
    "ts_query_new",
    c_void_p,
    c_void_p,
    c_char_p,
    c_uint32,
    POINTER(c_uint32),
    POINTER(c_uint32),
)
_query_capture_name = _bind(
    "ts_query_capture_name_for_id", c_char_p, c_void_p, c_uint32, POINTER(c_uint32)
)
_cursor_new = _bind("ts_query_cursor_new", c_void_p)
_cursor_exec = _bind("ts_query_cursor_exec", None, c_void_p, c_void_p, Node)
_cursor_next = _bind("ts_query_cursor_next_match", c_bool, c_void_p, POINTER(_Match))


def node_range(node):
    return Range(
        _node_start_point(node),
        _node_end_point(node),
        _node_start_byte(node),
        _node_end_byte(node),
    )


def range_without_children(node):
    """The parts of a node that its named children do not cover."""
    whole = node_range(node)
    parts = []
    point, byte = whole.start_point, whole.start_byte
    for i in range(_node_child_count(node)):
        child = node_range(_node_child(node, i))
        if child.start_byte > byte:
            parts.append(Range(point, child.start_point, byte, child.start_byte))
        point, byte = child.end_point, child.end_byte
    if whole.end_byte > byte:
        parts.append(Range(point, whole.end_point, byte, whole.end_byte))
    return parts


class Grammar:
    """One grammar and one query. Lives as long as the program, so never freed."""

    def __init__(self, library, symbol, query):
        self._library = ctypes.CDLL(library)
        language_function = getattr(self._library, symbol)
        language_function.restype = c_void_p
        language_function.argtypes = ()
        language = language_function()

        self._parser = _parser_new()
        if not _parser_set_language(self._parser, language):
            raise RuntimeError(f"{library} does not fit the installed tree-sitter")

        source = query.encode()
        offset, error = c_uint32(), c_uint32()
        self._query = _query_new(
            language, source, len(source), byref(offset), byref(error)
        )
        if not self._query:
            near = source[offset.value : offset.value + 40].decode(errors="replace")
            raise RuntimeError(f"bad query for {symbol} (error {error.value}): {near}")
        self._cursor = _cursor_new()
        self._names = {}

    def matches(self, source, ranges=None):
        """Yield one {capture name: node} per match. Use the nodes before the
        next step of the loop: the tree is freed when the loop ends."""
        if ranges:
            array = (Range * len(ranges))(*ranges)
            if not _parser_set_ranges(self._parser, array, len(ranges)):
                return
        tree = _parser_parse(self._parser, None, source, len(source))
        if not tree:
            return
        try:
            _cursor_exec(self._cursor, self._query, _tree_root(tree))
            match = _Match()
            while _cursor_next(self._cursor, byref(match)):
                found = {}
                for i in range(match.capture_count):
                    capture = match.captures[i]
                    # Copied, because tree-sitter reuses the captures' memory.
                    node = Node.from_buffer_copy(capture.node)
                    found[self._name(capture.index)] = node
                yield found
        finally:
            _tree_delete(tree)

    def _name(self, index):
        if index not in self._names:
            length = c_uint32()
            name = _query_capture_name(self._query, index, byref(length))
            self._names[index] = name[: length.value].decode()
        return self._names[index]
