# Jotline from the shell

`jotline` with no command opens the app. Every other command works on the same
vault from your shell and scripts. `jotline --help` groups the commands by task
with examples, and `jotline COMMAND --help` shows one command's options.

## Commands

| Task | Commands |
| --- | --- |
| Capture | `capture`, `append`, `prepend`, `daily` |
| Find | `list` (or `search`), `open`, `backlinks`, `tags`, `workspaces` |
| Tasks | `tasks`, `done` |
| Notes | `move`, `tag`, `attach`, `attachments`, `edit`, `trash`, `rename`, `actions`, `run`, and `encrypt` / `decrypt` when encryption is available |
| Export and import | `export`, `import` |
| Vault care | `backup`, `backups`, `restore-backup`, `recoveries`, `doctor`, `stats`, `filenames`, and `encryption` when a key or the extra is present |
| Setup | `path`, `completion`, `desktop` |

`encrypt`, `decrypt` and `encryption` stay off this list until the
`jotline[encryption]` extra is installed or the default vault has a key file.
The commands still run when you type them. Jotline does not sync; `jotline doctor`
points at [Git or Syncthing](sync.md).

```sh
jotline capture "A thought before I forget"
printf 'Meeting notes\n\nNext step: draft the outline\n' | jotline capture
jotline capture --daily "- [ ] Send the outline"
jotline capture --daily --date yesterday "A thought from last night"
jotline daily
jotline daily --date 2026-09-14
jotline append NOTE_ID 'Next step'
printf 'Introduction' | jotline prepend NOTE_ID
jotline list '#work'
jotline search 'tag:work -blocked' --json
jotline open milk
jotline edit milk
jotline move "Buy milk" projects
jotline trash "Buy milk"
jotline trash milk --yes
jotline rename milk "Oat milk"
jotline backlinks last
jotline tag NOTE_ID ideas project/topic
jotline tasks
jotline done 3f9a8c21:4
jotline export last --output plan.html
jotline import ~/Downloads/meeting.md
jotline actions
jotline run ACTION_NAME NOTE_ID > output.md
jotline stats
jotline doctor
jotline backup
jotline backups
jotline restore-backup ~/Downloads/backup.zip
jotline recoveries
jotline filenames migrate --dry-run
jotline filenames migrate
jotline filenames revert --dry-run
jotline path
jotline desktop install
```

## Global options

| Option | Effect |
| --- | --- |
| `--vault PATH` | Use this vault folder instead of the default |
| `--workspace NAME` | Use this workspace instead of the last one selected in the app |
| `--new-workspace` | Let `--workspace` name a workspace that does not exist yet |
| `--unlock` | Ask for the encryption passphrase first so encrypted notes are included |
| `--version` | Print the version |

Global options work before or after the command, so `jotline --vault X list`
and `jotline list --vault X` are the same. When both are given, the value after
the command wins.

A `--workspace` that names no existing workspace is refused rather than quietly
starting a new one. Read commands report `No workspace named X`; captures,
imports and other writes ask you to add `--new-workspace` to create it.
Workspaces created in the app, and `default`, always count. `actions`, `backup`,
`backups`, `restore-backup`, `doctor`, `encryption` and `filenames` cover the whole vault and do
not check the name. A desktop capture launcher bound to a workspace adds
`--new-workspace` for you, so its first capture can create it.

```sh
jotline workspaces
jotline --workspace work                       # open the app in that workspace
jotline --workspace work capture 'Meeting #team'
jotline capture --workspace work --daily 'Today’s progress'
jotline --workspace research --new-workspace capture 'First note here'
jotline list '#team' --workspace work
```

## Naming a note

Every command that takes a note uses the same rule: `open`, `export`, `append`,
`prepend`, `tag`, `attach`, `backlinks`, `done`, `run`, `edit`, `move`, `trash`,
`rename`, and `encrypt` / `decrypt`. In order:

1. a file named exactly that, without `.md` (`jotline export buy-milk--a1b2c3`),
   which opens the note ID stored in the file,
2. a unique prefix of at least four characters (`jotline append 3f9a 'Next step'`),
   including the short ID in a readable filename, or the full ID,
3. the note's exact title in any letter case (`jotline export 'Weekly review'`),
   including a title written with Markdown markers, such as `- [ ] buy milk`,
4. the one title that clearly matches best (`jotline export milk`).

`export`, `append`, `prepend`, `tag`, `attach`, `backlinks`, `done`, `run`, `edit`,
`encrypt` and `decrypt` take that closest title on their own. `move`, `trash` and
`rename` do not. At a terminal they ask first. Pass `--yes` to accept it
without asking. Outside a terminal, without `--yes`, they refuse and list the
candidates. An ID, a unique prefix, or an exact title is used immediately.

`last` is the most recently updated note in the workspace. A note whose full ID
is literally `last` still wins, and it is checked before the prefix rule.

A reference that matches several notes is refused. The error names each
candidate's ID and title (up to five, and how many more there are). Titles
never match notes in the trash or in another workspace. An ID prefix or exact
title that exists only in another workspace is still reported as that, rather
than as a loose title match here.

## Capture

`jotline capture TEXT` saves a new note in your default collection;
`--daily` appends to today's log instead, and `--date` picks another day
(`YYYY-MM-DD`, `today` or `yesterday`). With no text, piped stdin is read. At a
terminal with nothing piped, a small editor opens: see
[quick capture](quick-capture.md).

At a terminal, capture confirms in words: `Saved to inbox: <title> (<short id>)`
or `Added to daily log <date>`. Piped or redirected, it prints only the note ID,
for scripts.

### Clip a web page

```sh
jotline capture --url https://example.org/article
jotline capture --url example.org/article "Why I kept this"
```

`capture --url ADDRESS` fetches that page once and saves a new note in your
default collection: the page title as the heading, a `Source:` line with the
address, a `Clipped:` date, any text you gave as your own comment, then the
page's readable text as Markdown. Headings, paragraphs, lists, quotes, code,
links and tables are kept; scripts, styles, navigation, footers, forms and
frames are dropped. When the page marks its `<main>` or `<article>`, only that
part is kept. The same thing is in the app as `Ctrl+P` → **Clip a web page into
a new note…**.

This is the only Jotline command that uses the network, and it contacts only
the address you give, plus any web address that one redirects to (five
redirects at most). The request sends no cookie and nothing about your vault. A
proxy named in `HTTPS_PROXY` is used, as other command line tools do. Nothing
is fetched at start-up, in the background or on a timer.

A clip is plain text you did not write, so Jotline treats it that way. A
`#word`, a `[[link]]` or a task box in the page is escaped with a backslash, so
a page cannot tag itself, link to your notes or add to your task list. Images
are kept as their caption and address, not downloaded. The page must be HTML or
plain text, at most 5 MB, and answer within 15 seconds; a page that only shows
its text after running JavaScript clips as empty and is reported, not saved.
`--url` cannot be combined with `--daily`.

`append` and `prepend` put the text on its own line: when it would otherwise run
into the note, they add one line break in the note's newline style. Pass
`--no-newline` to join the text exactly as supplied.

Captures, `append`/`prepend` and imports read UTF-8. For text in another
encoding, pass `--encoding NAME` (for example `latin-1` or `cp1252`), or
`--replace-invalid` to keep going and substitute the undecodable bytes.

`daily` and `open` open the app on that note; `open` takes precedence over the
startup-page preference. Both need a terminal. If stdin or stdout is not a
TTY they exit with an error instead of drawing the app into a pipe. Every
update uses the normal locking, history and conflict detection.

## Capture, read and file without opening the app

Use these plain-text commands if your screen reader does not reliably announce
selections in the full-screen app. Run them directly in your terminal, without
redirecting output, to get plain-text confirmation sentences.

```sh
jotline capture 'Orchard plan'
jotline search orchard
jotline export NOTE_ID
jotline move NOTE_ID projects
jotline search orchard
```

Replace `NOTE_ID` with the ID from the search result. `export` prints the note
as Markdown; `open` launches the full-screen app. `move` changes the collection
without changing the note's ID or text and confirms the destination and title.
Choose `inbox`, `projects`, `areas`, `resources`, or `archive`. Use `trash` to
send a note to the trash, and restore it from the app before moving it again.
When redirected, `move` prints just the note ID; `--json` prints its metadata.

## Edit, trash and rename

```sh
jotline edit milk                 # open the note in $EDITOR
jotline edit last --json
jotline trash "Buy milk"          # exact title: move it, no question
jotline trash milk --yes          # closest title, for a script
jotline rename milk "Oat milk"    # asks at a terminal; new title, same ID
```

`edit` uses the same editor as the app: `$JOTLINE_EDITOR`, then `$VISUAL`, then
`$EDITOR`. The editor is given the note file and, after it exits, Jotline reads
that file back. An encrypted note stays in Jotline, because the file on disk
holds sealed text. There is no permanent delete. `trash` moves the note to the
trash collection and leaves the file in place; restore it from the app. A closest
title match is not enough on its own: `trash` and `rename` ask at a terminal, or
take `--yes`. Outside a terminal without `--yes` they refuse and list the
candidates. An exact title or ID prefix still runs immediately. `rename`
changes the title and keeps the ID, so a `[[id]]` link still points at the note.
A note that starts with a Markdown heading keeps that heading mark. All three
accept `--json`.

## Find

`jotline list QUERY` (or `jotline search QUERY`) prints ID, collection and title
for each matching note. The query uses the same syntax as the app's search:
words, `#tags`, `"exact phrases"`, `-excluded`, `tag:work`, `title:"..."` and
date operators. See [search syntax](navigation.md#search-syntax).

`--limit N` prints at most N notes. `--sort` is `updated` (the default, newest
first), `created` (newest first) or `title` (A–Z). Starred notes stay first, as
they do in the app. `search` takes the same options.

`backlinks NOTE` prints the notes that link to a note and the notes it links to.
`--mentions` adds the notes that write its title without linking it
([unlinked mentions](writing.md#unlinked-mentions)).
`tags` lists tags and counts in the workspace, `workspaces` lists workspaces.

## Tasks

Every Markdown checkbox line (`- [ ] Call Sam`) in any note is a task. Give it a
due date with `due:2026-09-20`, or the `📅 2026-09-20` form some other apps use.

```sh
jotline tasks                      # open tasks in this workspace, dated ones first
jotline tasks '#coaching' --due today
jotline tasks --due week           # overdue, today and the next seven days
jotline tasks --done --json
jotline done 3f9a8c21:4            # check off the task on line 4 of that note
jotline done 3f9a8c21:4 --undo
```

Each line shows `NOTE:LINE`, the checkbox, the due date (or `-`), the task and
the note's title. Line numbers move when a note is edited, so list tasks again
before `done`; it refuses a line that is no longer a task. `--due` takes a date,
`today`, `tomorrow` or `week`. Ticking a [task that repeats](writing.md#tasks-that-repeat)
prints a second line, `[ ]` and the next task, which now sits on the line you
named; `--json` output carries each task's rule as `repeat`. Tasks in the trash and
inside fenced code blocks are ignored. Tasks in locked encrypted notes are left
out with a warning; pass `--unlock` to include them.

## Attachments

```sh
jotline attach 'Trip notes' ~/Pictures/map.png ~/Downloads/tickets.pdf
jotline attachments
jotline attachments --unused
```

`attach NOTE FILE…` copies each file into the vault's `attachments` folder and
adds a link for each on its own line at the end of the note: `![map.png](…)`
for an image, `[tickets.pdf](…)` for anything else. The originals are left
alone. Every file is read before the note is touched, so one bad path attaches
nothing to the note. A file can be at most 25 MB. At a terminal the command
confirms in words; piped, it prints the note ID, and `--json` adds the stored
names.

`attachments` lists every stored file with its size and how many notes link to
it, across all workspaces. `--unused` lists only the files no note links to.
Jotline never deletes an attachment; remove an unused one yourself. More in
[your vault](vault.md#attachments).

## Export

```sh
jotline export NOTE_ID > note.md
jotline export last --output plan.html
jotline export 'Weekly plan' --output ~/Documents/plan.docx
jotline export 3f9a --format pdf --output plan.pdf --force
```

The format comes from `--format` or the output file's extension. Without
`--output`, `export` writes Markdown (or `--format html`) to stdout, and it
never replaces an existing file without `--force`. Jotline builds the HTML
itself. Word files use pandoc or LibreOffice, and PDFs use Chromium, Google
Chrome, Microsoft Edge, LibreOffice or pandoc with a PDF engine, whichever is
installed. If no converter is installed, or LibreOffice is installed but cannot
convert, the error says so and suggests exporting HTML instead. Checkboxes print
as ☐/☒ and `[[links]]` as their titles. Raw HTML in a note is shown as text and
images become links, so an export never contacts a server and reads no file
outside the vault. The exception is an image you [attached](#attachments): it
is written into the HTML, Word or PDF copy. With `--output`, a Markdown export
also copies the note's attachments into an `attachments` folder beside the
file, and an HTML export copies the attached files that are not images; the
command says where they went on stderr.

Stdout export preserves the note body, including its line endings, and ends
with a newline when the note does not already have one, so the next shell
prompt starts on its own line. A file written with `--output` is the note
itself, with no extra newline. Export and `run` to an interactive terminal
refuse control characters (escape sequences, bidirectional overrides) unless
you pass `--raw`; ordinary text such as CRLF endings, joined emoji and soft
hyphens prints normally.

## Import

`jotline import FILE` copies a regular UTF-8 file into a new note in your
default collection; the original is left untouched. Folders and Drafts
`.draftsExport` libraries preview first:

```sh
jotline import ~/Downloads/notes --recursive          # preview
jotline import ~/Downloads/notes --recursive --apply  # import
jotline import ~/Downloads/library.draftsExport       # preview
jotline import ~/Downloads/library.draftsExport --apply
```

Preview prints one tab-separated row per source. `--preview` reviews a single
file first, and `--duplicates copy` creates separate copies instead of skipping
matches. To move notes between Jotline vaults, add `--jotline-notes` so each note
keeps its collection, star and dates; without it a Jotline header stays in the
note as text. A single file with that flag is imported at once. A folder still
needs `--apply`. See [import and recovery](import-recovery.md) for limits, exit
status and the Drafts field mapping.

## Actions

`jotline actions` lists saved local actions and `jotline run ACTION NOTE` runs
one on a note, writing any export step to stdout. Recipes run only built-in
steps; there is no shell evaluation. See [local actions](actions.md).

## Vault care

`doctor` checks the runtime, vault path, settings, lock, templates, history,
backups, limits, recovery copies, displaced conflict files and readable note
counts. It prints diagnostics rather than note bodies and exits nonzero when it
finds a problem. It warns when the vault folder is not writable. `backup`
writes a ZIP now, `backups` lists the archives and checks they open (quarantined
daily archives print as `quarantined`), and `recoveries` lists inbox copies
saved after an external change. `filenames migrate` names notes with a title
slug and a short ID; `filenames revert` names them with the note ID again.
`--dry-run` changes nothing and writes no backup. In a terminal, a real run
prints that plan and asks on the terminal itself, the same way `trash` and
`rename` ask, and continues only after you answer yes. Declining changes
nothing and exits nonzero. Without a terminal it refuses unless you pass
`--yes`. It then writes a ZIP, renames, and turns
the setting on or off only when every planned rename succeeds. It exits
nonzero when two copies of a note disagree, and then nothing is renamed. The
Settings switch does not rename files; this command is how readable filenames
are turned on. `stats` prints workspace counts (notes, inbox
captures, open tasks, tags) without note bodies. See
[your vault](vault.md#history-and-backups).

`restore-backup ZIP` validates the archive and previews its date, note and
template counts, settings, encryption key, and skipped files without writing
anything. Pass `--to` to check a destination, and add `--apply` to restore:

```sh
jotline restore-backup ~/Downloads/backup.zip --to ~/recovered-notes
jotline restore-backup ~/Downloads/backup.zip --to ~/recovered-notes --apply
jotline --vault ~/recovered-notes
```

The destination must be a new folder under an existing parent, outside the
active vault. If you use a non-default vault, pass its path with `--vault`
(the destination is still set separately with `--to`). The command can also
recover a copied ZIP when the original vault no longer exists. It never
restores into or switches the current vault.

## Scripts and empty results

`list`, `tags`, `workspaces`, `actions`, `tasks`, `stats`, `backlinks`,
`doctor`, `backups`, `recoveries`, `edit`, `trash`, `rename` and `filenames` accept
`--json`. Warnings go to stderr, so stdout stays valid JSON. `list --json`
returns metadata and tags, not note bodies. `edit`, `trash` and `rename` print
the note's id, title, collection, workspace, dates and star.

When there is nothing to print, `list`, `tasks`, `tags` and `actions` explain
why on stderr, and only at a terminal; scripts see the same empty output as
before. `jotline run` with no actions set up points at
[docs/actions.md](actions.md).

On a new install, before the first capture, the read commands `list`, `tasks`,
`stats`, `tags`, `workspaces`, `recoveries` and `backups` print an empty result
and exit 0, and create nothing. `doctor` says where the vault will be created.
A `--vault` that points at a file is refused with a message saying so.

## Environment variables

| Variable | Effect |
| --- | --- |
| `JOTLINE_VAULT` | Default vault folder; `--vault` still overrides it ([vault location](vault.md#where-notes-live)) |
| `XDG_DATA_HOME` | Base for the default vault on Linux, and on macOS when set explicitly |
| `JOTLINE_PASSPHRASE` | Encryption passphrase for scripts; a wrong one only fails commands that need it, others warn and leave encrypted notes locked |
| `JOTLINE_EDITOR`, `VISUAL`, `EDITOR` | Editor for `jotline edit` and **Edit this note in $EDITOR**, checked in that order |
| `JOTLINE_TERMINAL` | Terminal that `jotline desktop launch` opens capture in ([quick capture](quick-capture.md#choosing-the-terminal)) |

## Shell completion

Completion covers commands, options, note IDs, tags, workspaces and action
names, and follows any `--vault` or `--workspace` already on the line.

```sh
# bash: add to ~/.bashrc
eval "$(jotline completion bash)"
# zsh: add to ~/.zshrc after compinit
eval "$(jotline completion zsh)"
# fish: add to ~/.config/fish/config.fish
jotline completion fish | source
```
