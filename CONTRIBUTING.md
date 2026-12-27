# Taking part

Reports, ideas and changes are welcome.

| You have | Go to |
| --- | --- |
| A problem or an idea | [An issue on GitHub](https://github.com/flouda-io/lull/issues/new/choose) |
| A change | A pull request on GitHub, see below |
| A security problem | Not in public: write to `@flouda:matrix.org` on Matrix |

## What fits Lull

The name is the test: if something doesn't belong in an app called Lull, it doesn't go in.
So a good idea can still be the wrong one here.

**Likely to fit:** fixing what doesn't work, anything that keeps notes safer, and making
something faster, simpler or calmer.

**Rather not:** what is under [Not planned](README.md#not-planned), and new settings.

Please ask in an issue before you write something bigger. It would be a pity if you spent
days on something that doesn't fit.

## Make a change

1. Fork [the repository on GitHub](https://github.com/flouda-io/lull), and run Lull
   [from the repository](README.md#from-the-repository). `lull --profile test` keeps your own
   sessions and history out of it. Try it on copies of your notes.
2. Keep it to one topic, and write like the code around it: short comments that say why,
   and simple words.
3. Add a test if it can be tested without a window, and change the README if something works
   differently afterwards.
4. Run the tests and [ruff](https://docs.astral.sh/ruff/):

   ```bash
   python -m unittest tests/test_*.py
   ruff check . && ruff format --check .
   ```

5. Open a pull request. Say what it changes and why, and how you tried it. For something
   visible, add a picture.

Only send what you understand and have tried yourself, whatever tools you wrote it with.

## What happens then

I read it and try it. GitHub only has a copy of Lull, so I merge it in
[its own repository](https://git.flouda.net/arch/lull), and it comes back to GitHub from there.
You stay the author of your commits. If I don't take it, I say why.

This is a personal project, so an answer can take a while.

What you contribute is published under the same license as Lull, the
[GPL, version 3 or later](LICENSE).
