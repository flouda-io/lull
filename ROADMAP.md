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
- [x] Show clearly which tab is active, because `dd` means something else in each.
- [x] Show the current note's path, relative to the vault, at the bottom middle. It is on
  the same row as the mode and the `:` line, and stays when the panel is closed. A long
  path loses its start, not the note's name. It makes room when a `:` line gets long.
- [x] Always show the viewing mode at the bottom right: live, read-only or source. A
  click goes to the next one, and the keyboard stays in the note.
- [x] Rename the normal viewing mode to live, and `:normal` to `:live`. Vim's mode at the
  bottom left says "normal" too.
- [x] A small dot for unsaved changes: after that path, and beside the note in the Files
  and Open tabs. In the Files tab it has to be drawn, not typed, because the
  text there is the file's name.
- [x] Colors in the Files tab, instead of bold. Bold also makes the spaces before the
  name narrower, so it sits a bit too far left.

  | Note | Color |
  | --- | --- |
  | the current one | the accent |
  | other open ones | normal text |
  | closed ones | a dimmed gray that is still easy to read |

  Like all colors, they come from the theme and can be changed in `gtk.css`.

| Tab | What it lists | `Enter` | `dd` |
| --- | --- | --- | --- |
| Files | the folder, as now | open | trash, after `:w` and a question |
| Open | open notes, latest first, unsaved ones marked | go to it | close, and ask if unsaved |
| Search | matching lines, grouped by note | go to the line | nothing |
| Recent | recently edited notes, latest first | open | take it off the list |
| History | the written versions of the open note, as a tree | go to that version | nothing |

### Keys

| Key | What it does |
| --- | --- |
| `\` | open the panel on its last tab, or close it from inside |
| `Ctrl+\` | open the Open tab |
| `Ctrl+/` | open the Search tab and type a new search |
| `Ctrl+Shift+R` | open the Recent tab |
| `Ctrl+Shift+H` | open the History tab |
| `Tab` `Shift+Tab` | next or previous tab, in the panel's normal mode only |
| `Ctrl+^` `Ctrl+6` | back to the previous note |

`Tab` still indents while typing a name, and picks a suggestion in the `:` line.
`Ctrl+F` stays vim's page down, because `/` already searches the note.

## 2. Buffers

- [x] Give each open note its own view, buffer, preview and vim, and show one at a
  time.
- [x] Share yanked and deleted text between notes, visual blocks too.
- [x] Undo, cursor and scroll position survive switching notes.
- [x] The Open tab, and `Ctrl+^` or `Ctrl+6`.
- [x] Show the other open notes in the Files tab with their own color, and the dot for
  unsaved changes on each of them.
- [x] `:q` closes a note. `:wa`, `:qa` and `:wqa` cover all open notes.

## 3. Sessions

- [x] Bring back the open notes, where the cursor was, unnamed notes and unsaved text.
- [x] Every unnamed note gets a UUID, and the session keeps it under that until it is
  saved or closed. From step 2 on, `Ctrl+O` can go back to one by its UUID.
- [x] Bring back the settings: `:width`, text sizes and the panel's width.
- [x] Bring back the panel: open or closed, its tab, the open folders and the cursor.
- [x] Every directory can be a vault, with its own session, stored in its own place.
  `lull folder` continues its session, or starts one with a new note. `lull note.md` opens
  the note in the session of the directory it is in.
- [x] `:vault path` switches to another vault and its session in the same window. The
  old session is stored first, unsaved text included, so there is nothing to ask. The
  `:` line suggests vaults that were open before.
- [x] Remember what each file looked like on disk, so that restoring unsaved text
  never hides a newer version.
- [x] Notice when an open note changes on disk, not only when saving.

The first window on a vault owns its session. A second one starts empty and says so.

## 4. Search across the vault

- [x] The Search tab: the note's name, with a short piece around each match below it.
- [x] The same patterns as `/`. Capital letters only count if you type one, in both.
- [x] Stay quick while typing, also in a big folder.

## 5. History

Lull keeps every version of a note that was written, as a tree. Vim's own undo stays as it
is for the edits in between.

### Where everything is kept

- [x] One tree of folders in `~/.local/state/lull` that mirrors the real ones. What belongs
  to a note is in one place, whichever vault it is opened from. Vaults can be inside each
  other. Only a folder that was opened as one gets a session.
- [x] Unsaved text belongs to the note. Notes without a name belong to the vault.
- [x] A symlink in a vault belongs to that vault, as a note of its own.
- [x] `--profile name` for a separate set of all this.
- [x] It follows a note or folder that the Files tab renames or moves.

### Recent

- [x] The Recent tab: the notes edited in this vault, also the closed ones, with the dot for
  unsaved changes. The session remembers them.

### Versions

- [x] Every `:w` adds a version, unless nothing changed. The first one also keeps the file as
  it was before. Each is stored whole and compressed, so that one damaged version can't
  break the others.
- [x] A change by another program becomes a version too.
- [x] At most 1,000 for each note, and the oldest go first. None go because of their age.
- [x] `:clear-history` for the open note, after a question.

### The History tab

- [x] A tree with thin lines, and the number and age of each version. The current one stands
  out.
- [x] Moving through it shows the note as it was in that version. `Enter` takes it, and
  leaving the tab brings the text back.
- [x] Text that was not written yet is kept aside, at the top. The next `:w` makes a
  version of it.
- [x] When `u` has no edits left, it goes to the version before. `Ctrl+R` goes the other way,
  along the latest branch.

## Any time

### Links and images

- [x] Show plain website addresses as links, without `[]()`.
- [x] Show images written as `![]()`.
- [x] Paste images from the clipboard. They go into `attachments/` next to the open
  note, which is created if needed.
- [x] Notes with `![]()` show as a link, not as the whole note.
- [x] Correct the links to a note when it is moved or renamed, after asking. Warn about
  those that can't be corrected.
- [x] Correct the links in a note without a name when the first `:w` puts it in a folder.

### Writing

- [x] Emoji such as `:sweat_smile:`, with suggestions that show the emoji. The emoji
  itself goes into the file, because that works everywhere.
- [x] Templates from a `templates` folder in the vault: `:template name` puts one in the
  note. No placeholders.

### Rendering

- [x] Let any wide table column wrap, not only the last one. Two examples in
  `yam-resource-requirements.md`: one long cell makes a whole column wide in 9.1, and
  the Redis table in 5.2 doesn't line up at all.
- [x] Empty lines in a code block lose the block's background.

### An application

- [x] A logo, and an entry for application launchers.
- [x] `lull --last` goes on in the folder that was opened last. The launcher runs it.
- [x] `:help` opens the README in a new note.
- [x] Open `.md` files from other programs, such as a file manager, in the vault they
  belong to. Lull never makes itself the default.
- [x] An Arch package.

## Later

These wait until the feature they belong to works.

- [x] **Images in unnamed notes** go into `attachments/` in the vault's root. The first
  save moves them next to the note, and corrects their paths in it.
- [x] **Moving a note to another folder** must not break its images.

## Not planned

Plugins, macros, a graph view, ribbons, sync, a tab bar over the note, or a maze of settings.

## Someday

- [x] `:hjkl` says "you know you can use `w`, right?"
