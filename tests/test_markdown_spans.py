# SPDX-License-Identifier: GPL-3.0-or-later
"""Tries what is hidden around code, and that parsing with a cache gives the same as
without. Run it with python -m
unittest tests/test_markdown_spans.py"""

import random
import unittest
from unittest.mock import patch

from lull import markdown_spans
from lull.markdown_spans import parse

TEXT = """# Title with `code` and *more*

Some *prose* with **bold** text, a [link](other.md) and https://example.com here,
that *goes on
to the next* line. İş ~~gone~~ www.example.com/a_b_c <https://example.org>

![picture](a.png)
![](plan.md) and ![text](plan.md#part)

- ![picture](a.png)
- first **item**
    1. ![picture](a.png)
    3. nested [link](x.md#a)
- [ ] a *task*

> [!NOTE] a *quote*
> with ![picture](a.png)
> **bold
> on** two lines
> > deeper `code`

| Name | *Value* |
|------|:-----:|
| **iş** | `two` | 
| **iş** | [a](b.md) https://example.com |

```python
x = "*no* `text`"
```

Setext *heading*
===

Some *prose* with **bold** text, a [link](other.md) and https://example.com here,
"""
PIECES = ("*", "**", "`", "\n", "\n\n", "> ", "- ", "| ", "[", "](a.md)", "![](a.png)")
PIECES += ("ş", " ", "    ", "```\n", "# ", "https://a.org", "<", "\\", "~~", "_", "x")


def colors(_language, code):
    return [(0, len(code), "#ffffff")] if code else []


class Fences(unittest.TestCase):
    def kinds(self, text):
        """What is a fence, and what is hidden, on each line."""
        return [
            [
                (span.kind, line.text[span.start : span.end])
                for span in line.spans
                if span.kind in ("fence", "mark", "dim")
            ]
            for line in parse(text, colors)
        ]

    def test_only_the_language_stays(self):
        found = self.kinds("``` python\nx = 1\n```")
        self.assertEqual(found[0], [("mark", "``` "), ("dim", "python")])
        self.assertEqual(found[1:], [[], [("fence", "```")]])

    def test_without_a_language(self):
        found = self.kinds("~~~~\nx\n~~~~  ")
        self.assertEqual(found, [[("fence", "~~~~")], [], [("fence", "~~~~")]])

    def test_in_a_quote(self):
        found = self.kinds("> ```\n> x\n> ```")
        self.assertIn(("fence", "```"), found[0])
        self.assertIn(("fence", "```"), found[2])


class Cache(unittest.TestCase):
    def test_edits(self):
        """Many edits at random, also ones that make a mess of the text."""
        for seed in range(12):
            pick, text, cache = random.Random(seed), TEXT, {}
            for step in range(60):
                self.assertEqual(
                    parse(text, colors, cache), parse(text, colors), (seed, step, text)
                )
                at = pick.randrange(len(text) + 1)
                if pick.random() < 0.6:
                    text = text[:at] + pick.choice(PIECES) + text[at:]
                else:
                    text = text[:at] + text[at + pick.randrange(1, 12) :]

    def test_only_what_changed_is_parsed_again(self):
        cache = {}
        parse(TEXT, colors, cache)
        inline = markdown_spans._INLINE
        with patch.object(inline, "matches", wraps=inline.matches) as matches:
            parse("New *line*\n\n" + TEXT, colors, cache)
            self.assertEqual(matches.call_count, 1)
            parse("New *line*\n\n" + TEXT.replace("first", "1st"), colors, cache)
            self.assertEqual(matches.call_count, 2)

    def test_forgets_what_is_gone(self):
        cache = {}
        parse(TEXT, colors, cache)
        parse("one *line*", colors, cache)
        self.assertEqual(len(cache), 1)


if __name__ == "__main__":
    unittest.main()
