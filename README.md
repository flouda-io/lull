# Lull

<img src="data/net.flouda.Lull.svg" alt="Lull logo" width="96">

A calm markdown editor for GTK, with vim keys.

The name is the test: if something doesn't belong in an app called Lull, it
doesn't go in.

## What works

- **Live preview:** markdown is styled as you write. Its syntax is hidden, except
  on the cursor's line and on selected lines, which show the source. While the keyboard
  is in the side panel, all of it is hidden.
- **Vim keys:** including visual block mode, search as you type, and `:` commands.
- **Your theme:** all colors come from your GTK theme.
- **Links:** follow them to headings, other notes and the web, and come back. Plain
  website addresses work too. Lull suggests notes and headings while you type a link.
- **Search** in all notes of the vault, as you type.
- **Lists, checkboxes, quotes and callouts** such as `[!NOTE]`.
- **Emoji:** type `:` and a name, such as `:tada` or `:sweat_smile`, and pick one from the
  list. The emoji itself goes into the file, so other programs show it too.
- **Notes** written as `![](plan.md)`, as a link to them.
- **Images** from your disk, for a `![](picture.png)` with a line for itself. Lull never
  loads any from the web. Pasted ones go into `attachments/` next to the note. As
  long as it has no name, that is in the vault's root, and the first `:w` moves them.
- **Tables** with lined-up columns that wrap, and **code blocks** with syntax highlighting.
- **A side panel** with the open notes, and the files of the folder as text you can edit.
  It stays hidden until you ask for it.
- **Plain files:** notes stay ordinary `.md` files. Lull follows changes that other programs
  make, and won't silently overwrite them.
- **Sessions:** close Lull whenever you like. Open notes and unsaved text come back.
- **Vaults:** every folder can be one, with its own session. `:vault` switches between them.

## Running it

Lull is developed on Arch Linux with Hyprland. On Arch, and systems based on it, install it
[from the AUR](https://aur.archlinux.org/packages/lull), with everything it needs. With an AUR
helper such as `paru` or `yay`:

```bash
paru -S lull
```

Or without one:

```bash
git clone https://aur.archlinux.org/lull.git
cd lull
makepkg -si
```

`sudo pacman -R lull` removes it. Your notes, sessions and history always stay.

### The newest commit

To package what is not released yet, build it from this repository:

```bash
git clone https://github.com/flouda-io/lull.git
cd lull/packaging
makepkg -fsi
```

That packages what is committed. To update Lull, run `git pull` and `makepkg -fsi` there.

### From the repository

To work on Lull itself, run it without the package. Install what it needs:

```bash
sudo pacman -S --needed python python-gobject gtk4 libadwaita gtksourceview5 tree-sitter tree-sitter-markdown
```

Put the `lull` command in your path, from the root of this repository:

```bash
ln -s "$PWD/bin/lull" ~/.local/bin/lull
```

### The command

| Command | What it opens |
| --- | --- |
| `lull` | the current folder, as you left it |
| `lull ~/notes` | that folder, as you left it. The first time, a new note |
| `lull ideas.md` | that note, or a new one with that name, in the session of its folder |
| `lull --last` | the folder you opened last. If there is none or it is gone, your home folder |
| `lull --last ideas.md` | that note, in the outermost folder around it that you opened before. If there is none, in its own folder. Your home folder does not count |
| `lull --profile work` | the same, but with sessions and unsaved text of its own |

You can leave out `.md`. Your `.md` files only change with `:w`, in the note or in the
Files tab.

The package also adds Lull to your application launcher. Without it, add the entry and logo
from the root of this repository:

```bash
mkdir -p ~/.local/share/applications ~/.local/share/icons/hicolor/scalable/apps
```

```bash
sed "s|^Exec=|Exec=$HOME/.local/bin/|" data/net.flouda.Lull.desktop >| ~/.local/share/applications/net.flouda.Lull.desktop
```

```bash
ln -s "$PWD/data/net.flouda.Lull.svg" ~/.local/share/icons/hicolor/scalable/apps/
```

The entry runs `lull --last`, also with a note that you open from another program. Lull never
makes itself the default for `.md` files. To do that yourself:

```bash
xdg-mime default net.flouda.Lull.desktop text/markdown
```

## Keys

The usual vim keys work. These are worth knowing:

| Key | What it does |
| --- | --- |
| `Enter` or `gd` | follow the link under the cursor, or the only one on the line |
| `Ctrl+O` | go back |
| `Ctrl+I` or `Tab` | go forward again |
| `%` | jump between matching brackets or quotes |
| `/` `?` `n` `N` `*` `#` | search |
| `Esc` | clear the search highlights |
| `Ctrl+V` | visual block |
| `y` | copy, to the system clipboard too |
| `p` | paste what was copied or deleted last, also an image |
| `Ctrl+Shift+C` | copy the selection in any mode |
| `Ctrl+Shift+V` | paste the clipboard, also while typing |
| `Ctrl+^` or `Ctrl+6` | go to the note you were in before, and back |
| `\` | open the panel, or go to it. In the panel: close it |
| `-` | open the panel with the files, or go there from another tab |
| `Ctrl+\` | open the panel with the open notes |
| `Ctrl+/` | search all notes in the vault |
| `Ctrl+Shift+R` | list the notes you edited last in this vault |
| `Ctrl+Shift+H` | show the history of this note |
| `Ctrl+H` `Ctrl+L` | go to the note, or to the open panel |
| `Ctrl+=` `Ctrl+-` `Ctrl+0` | bigger, smaller or normal text, in the note or the panel |

| Command | What it does |
| --- | --- |
| `:w` `:q` `:wq` | save this note, close it, or both |
| `:q!` | close this note and drop its unsaved changes |
| `:qa` | close Lull. All unsaved changes are still there next time |
| `:qa!` | close Lull and drop all unsaved changes, and all notes without a name |
| `:wa` `:wqa` | save all open notes that have a name, and also close Lull |
| `:w name` | name a new note, or save a copy of this one |
| `:w!` | save even if the file is read-only, changed on disk or already exists |
| `:new` | start an empty note. `:w name` names it |
| `:template name` | put the text of a note from `templates/` in this one |
| `:vault folder` | go on in another folder, in the same window |
| `:vault` | show which folder this is |
| `:e name` | open a note, or start a new one, in this vault |
| `:e` | read this note from disk again |
| `:e!` | the same, and drop unsaved changes. Without a file, your text stays |
| `:read-only` | never show the source, and refuse edits |
| `:source` | show nothing but the plain markdown text |
| `:live` | how a note starts: source on the cursor's line only |
| `:dim` | show all markdown syntax |
| `:hide` | hide it again |
| `:help` | open this text in a new note, to read, change or save |
| `:noh` | clear the search highlights, like `Esc` |
| `:retab` | turn the tabs in a note into 4 spaces each |
| `:clear-history` | delete the old versions of this note. It asks for a `!` first |
| `:width 100` | make lines about 100 characters long. Normal is 120 |

Closing the last note leaves you with an empty one. `:q` there closes Lull.

The bottom line shows vim's mode, the note's path and the viewing mode. A dot after the
path means unsaved changes. Click the viewing mode to go to the next one.

Click below the end of a note, or keep pressing `j`, to write there. Lull adds the
empty lines in between once you start.

Type `[text](` to get a list of the notes in this vault, open ones first. Typing on
narrows it down, by name or by path. `Tab` and `Shift+Tab`, or the arrow keys, move
through it. `Enter` puts the chosen one in, and `Esc` closes it. Eight are in sight at a
time. The same keys, or the mouse wheel, scroll to the rest.

A `#` lists headings: those of this note after `[text](#`, and those of another one after
`[text](note.md#`. While notes are listed, `#` takes the chosen one and goes on with its
headings, so `[](pla#` is enough.

`:` lists the commands in the same way, paths after `:e` and `:w`, folders after `:vault`,
and templates after `:template`. Before you type anything, `↓` or `Tab` goes into the
list, and `↑` brings back earlier commands.

A template is a normal note in the `templates` folder of the vault. `:template` puts its
text on the cursor's line if that is empty, or else below it. Its links and images keep
leading to the same places.

To fix a command or a search, move with `←` and `→`, `Home` and `End`, or by word with
`Ctrl+←` and `Ctrl+→`. `Ctrl+Backspace` and `Ctrl+Delete` delete a word.

Search patterns are Python regular expressions. Capital letters only count if you type one:
`cat` also finds `Cat`, but `Cat` finds nothing else. To search for exactly `cat`, add `\C`
anywhere, as in `cat\C`. `\c` does the opposite. This goes for every search in Lull.

## Open notes

Every note you open stays open, with its own undo history, cursor and viewing mode, and
with its unsaved changes. A note without a name stays too, as soon as there is text in
it.

`Ctrl+\` lists the open notes in the panel, the one used last on top. `Enter` goes to one
and leaves you in the panel, and `dd` closes it. To close several, select them with `V`
and press `d`. A note without a name is listed by its first line.

`Ctrl+Shift+R` lists the notes you edited last in this vault, up to 100, also the closed
ones. Here `dd` only takes a note off the list, until you edit it again.

The icons at the top of the panel are its tabs: files, open notes, search, recent notes
and history. `Tab` and `Shift+Tab` go through them, and the mouse shows their names.

When another program changes the file of an open note, the note follows, and the cursor
stays on its line. `u` brings the old text back. With unsaved changes, your text stays and
the bottom line tells you: `:w!` overwrites the file, `:e!` takes its version. If the file
is gone, `:w` creates it again.

## Vaults and sessions

The folder Lull is opened in is the vault. Each has its own session: its open notes with
their cursors and viewing modes, notes without a name, `:width`, `:dim` and
text sizes. The panel comes back too: open or closed, its width and tab, the open folders
and the cursor in the Files tab, and the last search. So do the notes you edited last, and
the earlier commands and searches that `↑` goes through.

Lull stores all this a second after you stop typing, and when you close it. Single
undo steps and the places `Ctrl+O` goes back to are not kept, but every version is.

If a file changed meanwhile, you get the new version. If you had unsaved text in it, you
keep that and Lull says so: `:w!` overwrites the file, `:e!` takes its version.

`:vault folder` stores this session and brings back that of the other folder. After
`:vault `, Lull suggests the folders you used before, the last one first. Type a path, such
as `~/`, to find others. It stays where it is if the other folder is open in another window.

Unsaved text belongs to the note, not to the vault. Vaults can be inside each other, and
`~/notes/work/plan.md` has the same unsaved text whether you open it from `~/notes` or from
`~/notes/work`. It follows a note that you move or rename in the Files tab. A symlink to a
note counts as a note of its own.

A second window on the same folder starts empty, and does not keep its notes without a name.
If two windows change the same note, the first one keeps its unsaved text. Before the
second one closes, it asks about what it can't keep.

### Versions

Every `:w` keeps that version of the note, and the first one also keeps the file as it was
before. A change by another program becomes a version too, once Lull notices it. Up to
1,000 are kept for each note, and then the oldest go. What you write after going back to an
earlier one becomes a branch.

They also keep what you deleted from a note, such as a password. Only you can read them, and
`:clear-history` deletes them.

`Ctrl+Shift+H` shows them as a tree in the panel, the latest one on top. While you move
through it, the note shows each version, at the first difference. `Ctrl+H` brings your text
back. `Enter` puts a version in the note, and `:w` then writes it to the file. `u` in the
note takes that back.

Without the panel, `u` first undoes single edits, and then goes on to the version before,
and the one before that. `Ctrl+R` goes the other way, along the latest branch. This also
works after closing Lull. Edits that `u` went past come back as one step, and until then
they wait in the History tab too.

The version in the note has its own color, and the one in the file is normal text. If you
had unsaved text, it waits at the top as "not written yet", also after closing Lull. `Enter`
brings it back. The next `:w` makes a version of it, as a branch of its own.

### Profiles

`lull --profile work` keeps all of this apart from what you do without it, or in another
profile. A new name starts a new profile. `:vault` also says which one you are in.

### Where it is

Nothing goes into your folders except the notes you save. Lull keeps the rest in
`~/.local/state/lull`, where each profile mirrors your folders:

```
default/home/you/notes/
  .lull/vault.json               the session, if you opened ~/notes as a vault
  .lull/unnamed/                 its notes without a name
  .lull/notes/ideas.md/          what belongs to ideas.md, such as unsaved text and versions
  work/.lull/notes/plan.md/      the same for work/plan.md
```

## Searching all notes

`Ctrl+/` opens the Search tab. From the second letter on, it lists the lines that match, below
the name of their note. Open notes come first, with their unsaved text, and notes without a
name count too. The patterns are the same as after `/`.

| Key | What it does |
| --- | --- |
| `Enter` while typing | stop typing |
| `Enter` on a line | go to it in its note. The panel stays open |
| `Enter` on a name | open the note, and stay in the panel |
| `n` `N` | next or previous match in the list |
| `Esc` | stop typing, and keep the list |
| `/` | type a new search |
| `↑` `↓` while typing | earlier searches |

In the note, `n` and `N` go on with the same search. `Ctrl+O` goes back to where you were, and
`Ctrl+L` to the list. It stops at 300 lines, and stays as it was found until you search again.
The session remembers the search and your place in the list, and searches again when you
come back.

## The files

The Files tab lists the folder, over the right side of the note. The list is text:
edit it with the usual vim keys, then `:w` makes the folder look like it. Lull shows
what will change and asks first, unless you only add new files.

When a note goes to another folder, the images you pasted into it move along, unless
another note shows them too. Lull corrects the paths of all others in the note, and lists
that in the question.

If links would break, the question says how many Lull can correct, and in which notes: `y`
makes the changes and corrects them, `n` makes the changes and leaves the links alone, and
`Esc` cancels everything. Links to what goes to the trash can't be corrected, so there it
only warns you. Corrected notes keep their earlier version in the history.

In a note without a name, links and images start in the vault's root. If the first
`:w name` puts it in another folder, Lull corrects them without asking.

`Enter` on a note opens it and leaves you in the panel. `Ctrl+H` goes to the note, and
the panel stays open until you close it with `\`. Drag its left edge to resize it, up to
half of the window.

| To | Do this |
| --- | --- |
| open a note or folder, or close a folder | `Enter` |
| rename | change the line |
| move | `dd`, then `p` where it should go. `>>` and `<<` move it in or out of a folder |
| copy | `yy` and `p`, then change the name |
| create | `o` and a name. End it with `/` for a folder |
| delete | `dd`. It goes to the trash, and its history is deleted for good |
| drop the changes | `:e!` |

`/` also finds what is in closed folders, and opens those from the second letter on.
`Esc` while typing closes them again.

The current note has its own color, other open ones are normal text, and closed ones are
dimmed. A dot means unsaved changes.

The end of a long name scrolls into sight when the cursor gets there.

If Lull or the computer crashes in the middle of such changes, the next start in this
folder puts everything back that did not go to the trash yet, and says so.

Hidden files are not listed. Opening or closing a folder clears the undo history.

## Colors

Lull picks fitting colors from your theme. To choose your own, define any of these
in `~/.config/gtk-4.0/gtk.css` and restart Lull:

```css
@define-color lull_h1 #cc241d;
@define-color lull_link #d65d0e;
```

| For | Names, each starting with `lull_` |
| --- | --- |
| The page | `background` `text` `accent` `selection` |
| The files in the panel | `folder` `current` `closed` |
| Headings | `h1` `h2` `h3` `h4` `h5` `h6` |
| Text | `bold` `bullet` `code` `link` `target` (a link's address) |
| Callouts, such as `[!NOTE]` | `note` `tip` `important` `warning` `caution` |
| Code blocks | `keyword` `string` `function` `type` `number` |

### The author's colors

These are the defaults of [Veonar](https://git.flouda.net/veonar/veonar), a desktop with
Lull as its markdown editor: Gruvbox, dark, with a green accent. The first part only changes
Lull:

```css
@define-color lull_text #fbf1c7;
@define-color lull_h1 #cc241d;
@define-color lull_h2 #d79921;
@define-color lull_h3 #98971a;
@define-color lull_h4 #689d6a;
@define-color lull_h5 #458588;
@define-color lull_h6 #b16286;
@define-color lull_link #d65d0e;
@define-color lull_target #98971a;
@define-color lull_bold #d79921;
@define-color lull_bullet #ebdbb2;
@define-color lull_important #b16286;
```

Lull takes everything else, such as the page, the panel and code, from the colors of your
theme. For the whole look, add these too. They recolor **all** GTK 4 and libadwaita apps that
read this file, not just Lull:

```css
@define-color accent_bg_color #b8bb26;
@define-color accent_fg_color #282828;
@define-color accent_color #b8bb26;
@define-color destructive_bg_color #ea6962;
@define-color destructive_fg_color #282828;
@define-color destructive_color #ea6962;
@define-color error_bg_color #ea6962;
@define-color error_fg_color #282828;
@define-color error_color #ea6962;
@define-color success_bg_color #8ec07c;
@define-color success_fg_color #282828;
@define-color success_color #8ec07c;
@define-color warning_bg_color #d8a657;
@define-color warning_fg_color #282828;
@define-color warning_color #d8a657;
@define-color view_bg_color #282828;
@define-color view_fg_color #d5c4a1;
@define-color window_bg_color #282828;
@define-color window_fg_color #d5c4a1;
@define-color headerbar_bg_color #282828;
@define-color headerbar_fg_color #d5c4a1;
@define-color headerbar_border_color #d5c4a1;
@define-color headerbar_backdrop_color #282828;
@define-color headerbar_shade_color rgba(0, 0, 0, 0.36);
@define-color headerbar_darker_shade_color rgba(0, 0, 0, 0.9);
@define-color sidebar_bg_color #282828;
@define-color sidebar_fg_color #d5c4a1;
@define-color sidebar_backdrop_color #282828;
@define-color sidebar_border_color rgba(0, 0, 0, 0.36);
@define-color sidebar_shade_color rgba(0, 0, 0, 0.25);
@define-color secondary_sidebar_bg_color #282828;
@define-color secondary_sidebar_fg_color #d5c4a1;
@define-color secondary_sidebar_backdrop_color #282828;
@define-color secondary_sidebar_border_color rgba(0, 0, 0, 0.36);
@define-color secondary_sidebar_shade_color rgba(0, 0, 0, 0.25);
@define-color card_bg_color rgba(235, 219, 178, 0.07);
@define-color card_fg_color #d5c4a1;
@define-color card_shade_color rgba(0, 0, 0, 0.36);
@define-color dialog_bg_color #32302f;
@define-color dialog_fg_color #d5c4a1;
@define-color popover_bg_color #32302f;
@define-color popover_fg_color #d5c4a1;
@define-color popover_shade_color rgba(0, 0, 0, 0.25);
@define-color thumbnail_bg_color #32302f;
@define-color thumbnail_fg_color #d5c4a1;
@define-color shade_color rgba(0, 0, 0, 0.25);
@define-color scrollbar_outline_color rgba(0, 0, 0, 0.95);
@define-color panel_bg_color #282828;
@define-color panel_fg_color #d5c4a1;
```

### The rest of the look

Veonar's other defaults that show in Lull. They count for the whole desktop too:

| What | Veonar's default |
| --- | --- |
| Style | dark |
| Font | Adwaita Sans 11 |
| Icons | Papirus-Dark |
| Cursor | Bibata-Modern-Classic, size 24 |

Install the font, icons and cursor first. Then:

```bash
gsettings set org.gnome.desktop.interface color-scheme prefer-dark
gsettings set org.gnome.desktop.interface font-name 'Adwaita Sans 11'
gsettings set org.gnome.desktop.interface icon-theme Papirus-Dark
gsettings set org.gnome.desktop.interface cursor-theme Bibata-Modern-Classic
gsettings set org.gnome.desktop.interface cursor-size 24
```

Code and tables use the desktop's monospace font. Veonar leaves that one as it is.

## The code

`bin/lull` starts it. Everything else is in `lull/`:

| File | Job |
| --- | --- |
| `main.py` | the command line, the window, which notes are open, and `:vault` |
| `note.py` | an open note: its text, view and vim |
| `session.py` | brings back a vault's session and unsaved text, and says when to store them |
| `session_files.py` | how those look on disk |
| `saving.py` | writes a note, and what it replaces into the history |
| `versions.py` | keeps every version of a note that was written |
| `version_tree.py` | where the lines and dots of that tree go |
| `profile.py` | where on disk they are |
| `disk_watch.py` | notices when the files of open notes change |
| `text_changes.py` | what differs between two versions of a text |
| `history.py` | the places `Ctrl+O` goes back to |
| `commands.py` | what the `:` commands do |
| `bottom_line.py` | mode, path and viewing mode below the note |
| `preview.py` | styles the text and hides syntax |
| `markdown_spans.py` | finds out what is what in the markdown |
| `addresses.py` | finds plain website addresses |
| `treesitter.py` | talks to the tree-sitter library |
| `list_layout.py` | lines up lists |
| `table_layout.py` | lines up tables |
| `table_widths.py` | how wide each column of a table gets |
| `table_cells.py` | cells that have to be drawn, because a column before the last one wraps |
| `broken_links.py` | finds links that a change in the Files tab would break, and their new addresses |
| `image_moves.py` | takes images along when a note gets its name or moves |
| `image_paste.py` | saves a pasted image, and writes its line |
| `images.py` | finds and loads images, and makes room for them |
| `text_layout.py` | what those three share |
| `note_view.py` | draws bullets, checkboxes, rules and quote bars |
| `zoom.py` | text sizes |
| `colors.py` | gets colors from the theme, and colors code |
| `vim.py` | the only way into vim |
| `key_sequence.py` | knows when a vim command is half typed |
| `text_objects.py` | finds what `iw`, `i"` or `%` mean |
| `vim_memory.py` | what vim remembers for all notes |
| `vim_block.py` | visual block mode |
| `yank_flash.py` | lights up yanked text for a moment |
| `command_line.py` | the `:` line |
| `completions.py` | what the `:` line suggests |
| `search.py` | search |
| `pattern.py` | what a typed search means |
| `typed_line.py` | the text and caret of those two lines |
| `suggestions.py` | the list of suggestions |
| `templates.py` | what `:template` puts in a note |
| `emoji.py` | what is suggested after a `:` |
| `links.py` | where links lead, and what is suggested for them |
| `files.py` | names, reading and writing of notes |
| `panel.py` | the side panel: width, edge and tabs |
| `list_tab.py` | what the tabs share |
| `explorer.py` | the Files tab |
| `note_list.py` | what the lists of notes share |
| `open_notes.py` | the Open tab |
| `recent.py` | the Recent tab |
| `edited.py` | remembers which notes were edited |
| `history_tab.py` | the History tab |
| `search_tab.py` | the Search tab |
| `vault_search.py` | searches all notes, in small steps |
| `line_origins.py` | remembers which file each of its lines stands for |
| `file_changes.py` | turns the edited list into changes on disk |
| `unfinished.py` | puts files back after a crash in the middle of that |

`data/` has the logo and the entry for application launchers, and `packaging/` the Arch
package.

Some parts have tests, which only touch a temporary folder:

```bash
python -m unittest tests/test_*.py
```

## Not planned

Plugins, a graph view, ribbons, sync, a tab bar over the note, or a maze of settings.

## Taking part

Problems, ideas and changes are welcome [on GitHub](https://github.com/flouda-io/lull). That is
a copy: Lull is developed in [its own repository](https://git.flouda.net/arch/lull).
[Taking part](https://github.com/flouda-io/lull/blob/main/CONTRIBUTING.md) says what fits, and
how a change gets in.

[Claude](https://claude.com/claude-code), Anthropic's AI, is a contributor to Lull.

## License

GPL-3.0-or-later
