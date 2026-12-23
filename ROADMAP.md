# Roadmap

The name is still the test: if something doesn't belong in an app called Lull, it
doesn't go in. New things stay out of sight until a key asks for them.

The steps are in order. What is under "Any time" depends on none of them.

## 0. Fix first

- [x] **Saving through a symlink.** Opening a symlinked note from the explorer and
  saving it replaces the link with a normal file, and the original stays old.
  `write` in `lull/files.py` should resolve the path first.
- [x] leave some margin between the top of the notes and lull's top. Match the bottom margin measured from the views end to the lull's bottom border.

## 1. The side panel

One panel with tabs, closed by default. It replaces a tab bar and any popup.

- [x] Split `explorer.py`: the panel (width, edge, showing and hiding) apart from
  the file list. Each tab is then its own small piece.
- [ ] Show clearly which tab is active, because `dd` means something else in each.
- [x] Show the current note's path, relative to the vault, at the bottom middle. It is on
  the same row as the mode and the `:` line, and stays when the panel is closed. A long
  path loses its start, not the note's name. It makes room when a `:` line gets long.
- [x] Always show the viewing mode at the bottom right: live, read-only or source. A
  click goes to the next one, and the keyboard stays in the note.
- [x] Rename the normal viewing mode to live, and `:normal` to `:live`. Vim's mode at the
  bottom left says "normal" too.
- [ ] A small dot for unsaved changes: after that path, and beside the note in the Files,
  Open and History tabs. In the Files tab it has to be drawn, not typed, because the
  text there is the file's name.
- [x] Colors in the Files tab, instead of bold. Bold also makes the spaces before the
  name narrower, so it sits a bit too far left.

  | Note | Color |
  | --- | --- |
  | the current one | the accent |
  | other open ones, once there are buffers | normal text, as all files have now |
  | closed ones | a dimmed gray that is still easy to read |

  Like all colors, they come from the theme and can be changed in `gtk.css`.

| Tab | What it lists | `Enter` | `dd` |
| --- | --- | --- | --- |
| Files | the folder, as now | open | trash, after `:w` and a question |
| Open | open notes, latest first, unsaved ones marked | go to it | close, and ask if unsaved |
| Search | matching lines, grouped by note | go to the line | nothing |
| History | recently edited notes, latest first | open | take it off the list |
| Undo | the open note's undo tree | go to that state | nothing |

### Keys

| Key | What it does |
| --- | --- |
| `\` | open the panel on its last tab, or close it from inside |
| `Ctrl+\` | open the Open tab |
| `Ctrl+Shift+F` | open the Search tab |
| `Ctrl+Shift+H` | open the History tab |
| `Tab` `Shift+Tab` | next or previous tab, in the panel's normal mode only |
| `Ctrl+^` `Ctrl+6` | back to the previous note |

`Tab` still indents while typing a name, and picks a suggestion in the `:` line.
`Ctrl+F` stays vim's page down, because `/` already searches the note.

## 2. Buffers

- [ ] Give each open note its own view, buffer, preview and vim, and show one at a
  time. All of these are tied to a single buffer today.
- [ ] Share yanked and deleted text between notes. Part of it is kept per vim now, so
  a block cut in one note would not paste in another.
- [ ] Undo, cursor and scroll position survive switching notes.
- [ ] The Open tab, and `Ctrl+^` or `Ctrl+6`.
- [ ] Show the other open notes in the Files tab with their own color, and the dot for
  unsaved changes on each of them.
- [ ] `:bd` closes a note. `:wa`, `:qa` and `:wqa` cover all open notes.

## 3. Sessions

- [x] Bring back the open notes, where the cursor was, unnamed notes and unsaved text.
- [x] Every unnamed note gets a UUID, and the session keeps it under that until it is
  saved or closed. From step 2 on, `Ctrl+O` can go back to one by its UUID.
- [x] Bring back the settings: `:width`, text sizes and the panel's width.
- [x] Bring back the panel: open or closed, its tab, the open folders and the cursor.
- [x] Every directory can be a vault, with its own session, stored in its own place.
  `lull folder` continues its session, or starts one with a new note. `lull note.md` opens
  the note in the session of the directory it is in.
- [ ] `:vault path` switches to another vault and its session in the same window. The
  old session is stored first, unsaved text included, so there is nothing to ask. The
  `:` line suggests vaults that were open before.
- [x] Remember what each file looked like on disk, so that restoring unsaved text
  never hides a newer version.
- [x] Notice when an open note changes on disk, not only when saving.

The first window on a vault owns its session. A second one starts empty, says so, and
still asks about unsaved changes when it closes.

## 4. Search across the vault

- [ ] The Search tab: the note's name, with a short piece around each match below it.
- [ ] The same patterns as `/`.
- [ ] Stay quick while typing, also in a big folder.

## 5. History and undo

- [ ] The History tab: recently edited notes, also the closed ones. The session
  remembers them.
- [ ] Lull's own undo, as a tree. GTK can't save its undo steps, and it forgets what was
  undone after a new edit. So Lull records the edits itself, and `u` and `Ctrl+R` use
  that instead. One visit to insert mode is one step, as in vim.
- [ ] The Undo tab: the open note's tree, where every state can be reached again.
- [ ] Keep the tree in the session's cache, so it survives closing Lull.
- [ ] When a file changed outside Lull, add that change to the tree as one more step.
  This needs the last text Lull knew, stored with the tree. Then no history is lost,
  and old steps never run on text they don't fit.

## Any time

### Links and images

- [ ] Show plain website addresses as links, without `[]()`.
- [ ] Show images written as `![]()`.
- [ ] Paste images from the clipboard. They go into `attachments/` next to the open
  note, which is created if needed.
- [ ] Notes with `![]()`. To decide: show the whole note, or only a link to it? mdBook
  won't show a whole note that way, and it is a lot more work.
- [ ] Warn when moving or renaming a note breaks links to it.

### Writing

- [ ] Emoji such as `:sweat_smile:`, with suggestions that show the emoji. To decide:
  put the emoji itself in the file, or keep the name? The emoji works everywhere.
- [ ] Templates from a `templates` folder in the vault.
- [ ] Macros. Recording has to happen before any other key handling, because Lull uses
  some keys before the built-in vim sees them.

### Rendering

- [ ] Let any wide table column wrap, not only the last one. Two examples in
  `yam-resource-requirements.md`: one long cell makes a whole column wide in 9.1, and
  the Redis table in 5.2 doesn't line up at all.
- [ ] Empty lines in a code block lose the block's background.

## Later

These wait until the feature they belong to works.

- [ ] **Images in unnamed notes** go into `attachments/` in the vault's root. The first
  save moves them next to the note, and corrects their paths in it.
- [ ] **Moving a note to another folder** must not break its images.
- [ ] **Undo files keep deleted text**, such as a password pasted by mistake. Only the
  user may read them, and there should be a way to clear them.
- [ ] **Undo files must follow a note** that the explorer renames or moves.
- [ ] **Undo files need a limit**, or they grow forever.

## Not planned

Plugins, a graph view, ribbons, sync, a tab bar over the note, or a maze of settings.

## Someday

- [ ] `:hjkl` says "you know you can use `w`, right?"
