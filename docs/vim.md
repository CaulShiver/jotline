# Vim keys

Jotline's editor can take Vim-style keys. They are off until you turn on
**Ctrl+, → Editor → Vim keys in the editor**. Off, nothing about the editor
changes.

With them on, a note with text opens in normal mode and an empty note opens in
insert mode, so a new thought can still be typed at once. The status line shows
the mode and any command you have started, such as `NORMAL 2d`.

This is the common core of Vim, not all of it. The last section lists what is
left out and what differs.

## Modes

| Key | Action |
| --- | --- |
| `i` `a` `I` `A` | Insert before or after the cursor, at the first character of the line, or at its end |
| `o` `O` | Open a line below or above, with the current line's indentation, and insert |
| `Esc` | Back to normal mode; in normal mode, drop a half-typed command |
| `v` `V` | Select characters or whole lines; the same key, or `Esc`, leaves |

Text selected with the mouse or `Shift+arrows` counts as a visual selection, so
`d`, `c`, `y` and the rest act on it.

## Motions

Each takes a count in front: `3w`, `5j`, `2f,`.

| Keys | Moves to |
| --- | --- |
| `h` `j` `k` `l` | Left, down, up, right. `Backspace` and `Space` are `h` and `l` |
| `w` `b` `e` | Next word, previous word, end of word. `W` `B` `E` count anything between spaces as one word |
| `0` `^` `$` | Start of the line, its first character, its end. `N\|` goes to column N |
| `gg` `G` | First line, last line; with a count, that line (`12G`) |
| `Enter` or `+`, `-` | First character of the next or previous line |
| `{` `}` | Previous or next blank line |
| `f`x `F`x `t`x `T`x | To, or just short of, the next or previous x on the line; `;` and `,` repeat it forward and back |
| `%` | The bracket that matches the next `(`, `[` or `{` on the line |
| `gj` `gk` | Down or up one line as wrapped on screen; `j` and `k` move by lines of the note |
| `/` `n` `N` `*` | Search this note, next match, previous match, search for the word under the cursor |
| `zz` | Scroll the cursor's line to the middle |

A search in lower case ignores case; one with a capital letter matches it
exactly. Search wraps at the ends of the note.

## Operators

An operator takes a motion or a text object, and a count on either side:
`dw`, `d2w`, `2dw`, `c$`, `y}`, `>ap`. Doubled, it takes whole lines: `dd`,
`3dd`, `cc`, `yy`, `>>`, `<<`.

| Key | Action |
| --- | --- |
| `d` | Delete |
| `c` | Change: delete, then insert. `cw` changes to the end of the word, as in Vim |
| `y` | Copy (yank). The text also goes to the clipboard |
| `>` `<` | Indent or outdent lines by two spaces |

| Key | Short for |
| --- | --- |
| `x` `X` | `dl`, `dh` |
| `D` `C` | `d$`, `c$` |
| `s` `S` | `cl`, `cc` |
| `Y` | `yy` |

Other changes: `r`x replaces the character under the cursor (`3rx` three of
them), `~` switches case and moves on, `J` joins the next line onto this one
with a single space (`3J` joins three lines), `p` and `P` put the last deleted
or copied text after or before the cursor, or below or above the line when it
was whole lines.

## Text objects

After an operator, or in visual mode: `i` for the inside, `a` to include what
surrounds it.

| Keys | Object |
| --- | --- |
| `iw` `aw`, `iW` `aW` | A word; `aw` takes the space after it |
| `i"` `a"`, `i'`, `` i` `` | Quoted text on the line; from before the quotes, the next one |
| `i(` `a(` or `ib`, `i[`, `i{` or `iB`, `i<` | Inside or around a bracket pair, across lines |
| `ip` `ap` | A paragraph; `ap` takes the blank lines after it |

So `ci"` rewrites a quotation, `da(` removes a parenthesis and its contents,
and `yip` copies a paragraph.

## Undo and repeat

| Key | Action |
| --- | --- |
| `u` | Undo. One command is one step, and so is everything typed in one stay in insert mode |
| `U` | Redo |
| `.` | Repeat the last change, including the text typed with it; `3.` repeats it three times |

## Jotline's own keys

Vim keys take only keys that type a character, plus `Esc`, `Enter`,
`Backspace` and `Delete`. Every `Ctrl` and `Alt` shortcut, the arrows and the
function keys keep doing what they do everywhere else in Jotline, in every
mode: `Ctrl+P` is still the command palette, `Ctrl+F` still searches notes,
`Ctrl+Z` still undoes.

`:` opens the command palette. `Esc` stays in the editor; `Ctrl+Tab` moves to
the next control.

## What is different or missing

- Redo is `U`, because `Ctrl+R` is a Jotline shortcut. Vim's own `U` (undo all
  changes on a line) is not there.
- One register. No named registers, marks, macros or `:` commands; notes save
  themselves, so there is no `:w`.
- `.` does not repeat a change made in visual mode.
- A count before `i`, `a` or `o` is ignored.
- `/` finds plain text, not a pattern, and cannot be used as a motion after an
  operator.
- `Ctrl+D`, `Ctrl+U`, `Ctrl+F` and `Ctrl+B` do not scroll; they are Jotline
  shortcuts. `Page Up` and `Page Down` do.
- The outliner and the quick-capture window keep their ordinary keys.
