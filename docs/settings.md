# Settings

Open Settings with **Ctrl+,**, or **Ctrl+P → Settings** if your terminal does
not send Ctrl+,. Change preferences with Tab, arrows and Space, then choose
**Save** (or Ctrl+S) to apply them. Escape cancels. **Use defaults** fills the
form with the original settings; nothing is kept until you save.

Themes preview as you browse: Save keeps the theme on screen, and Cancel or
Escape puts the previous one back. **Ctrl+P → Change theme** (type `theme`) is
the quick way: arrows preview each theme, Enter keeps and saves it, and Esc
goes back. A saved view with its own theme shows **(modified)** after you
choose another.

- **Themes:** thirty built-in palettes, plus optional Omarchy desktop follow
  on Linux. See [Omarchy](omarchy.md).
- **Editor:** line numbers, wrapping, current-line highlighting, Markdown
  highlighting, and list continuation on Enter.
- **Outliner:** open notes in outliner mode by default. See
  [the outliner](markdown.md#outliner).
- **Layout:** sidebar width, writing hints, and starting on a blank page.
  A new vault hides the note list, toolbar and hint until Ctrl+F, Ctrl+O or F8.
- **Workflow:** open a blank thought or today's log at launch, choose the
  collection for new thoughts, and sort notes by last edit, creation date or
  title (stars stay first).
- **Readable filenames:** the switch does not rename anything and does not turn
  the feature on. Saving it while it was off leaves the setting off and points
  you to `jotline filenames migrate`, which shows a plan, asks in a terminal,
  and backs up before renaming. `jotline filenames revert` puts the ID back in
  the filename. See [your vault](vault.md#what-is-in-the-folder).
- **Calendar weeks start on Sunday:** the daily log calendar starts its weeks on
  Monday unless this is on.
- **Pasting an image file's path attaches the image:** on by default. A terminal
  pastes a dropped file as its path; when that path is an image, Jotline copies
  it into the vault and inserts the link. Off, the path pastes as text. See
  [attachments](vault.md#attachments).
- **Vim keys in the editor:** off by default. On, the note editor has Vim's
  normal, insert and visual modes; Jotline's own shortcuts keep working in all
  of them. See [Vim keys](vim.md).
- **Autosave:** an interval from 0.2 to 5 seconds.
- **Daily template:** your own Markdown structure for new daily logs. `{{date}}`
  inserts the date. Existing daily logs are never replaced when the template
  changes.
- **Keyboard shortcuts** and **Outliner shortcuts:** see
  [changing a key](keyboard.md#change-a-key).

Settings live in `.jotline-settings.json` inside each vault and survive
restarts. Shell capture uses the same default collection and daily template.
Daily logs stay in the inbox unless you move them. Font family and size come
from your terminal. If the settings file cannot be loaded, Jotline starts with
defaults and the warning names the file.

![Jotline settings](settings.svg)
