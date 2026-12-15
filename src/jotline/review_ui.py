"""Open tasks across notes, and document export, composed into the main app."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from textual.containers import VerticalScroll
from textual.widgets import Input, Markdown

from .attachments import linked_names
from .export import (FORMAT_NAMES, ExportError, carry_attachments, export_bytes, image_embedder,
                     printable_markdown, suggested_name, write_export)
from .headings import heading_choices, heading_index
from .markdown_editor import MarkdownEditor
from .messages import failed
from .modal import Palette, TextPrompt
from .screens import MarkdownPreview
from .store import ConflictError
from .tasks import Task, gather, next_task_message, tick

UPCOMING_DAYS = 7
INBOX_CLEAR = "Inbox is clear. A capture leaves the inbox when you move it to another collection."


class Review:
    """Task list and export. Bound onto Jotline; not inherited."""

    def review_commands(self, Command):
        return [
            Command("tasks", "Open tasks across notes", self.show_tasks, group="everyday"),
            Command("tasks-due", "Open tasks due today or overdue", self.show_tasks_due, group="everyday"),
            Command("tasks-upcoming", "Upcoming tasks · overdue, today and the next 7 days",
                    self.show_tasks_upcoming),
            Command("task-done", "Tick off a task", self.choose_task_to_tick, group="everyday"),
            Command("export-html", "Export note as HTML…", lambda: self.prompt_export("html")),
            Command("export-docx", "Export note as Word document…", lambda: self.prompt_export("docx")),
            Command("export-pdf", "Export note as PDF…", lambda: self.prompt_export("pdf")),
        ]

    def action_process_inbox(self) -> None:
        if not self.save_current(explicit=True):
            return
        queue = self.vault.inbox_captures(self.workspace)
        if not queue:
            self.notify(INBOX_CLEAR)
            return
        self.active_view = None
        self.collection = "inbox"
        self.query_one("#search", Input).value = ""
        self.load_id(queue[0].id)
        remaining = len(self.vault.inbox_captures(self.workspace))
        self.refresh_notes()
        self.notify(f"Process this capture · {remaining} in inbox")

    def open_next_inbox_capture(self) -> None:
        queue = self.vault.inbox_captures(self.workspace)
        if not queue:
            self.notify(INBOX_CLEAR)
            return
        self.collection = "inbox"
        self.load_id(queue[0].id)
        self.refresh_notes()
        self.notify(f"Next inbox capture · {len(queue)} remaining")

    def task_label(self, task, today: date) -> str:
        """One task as the picker shows it, saying plainly when it is due.

        Overdue was already marked; today was not, and a task due today reads
        as just another dated line without it.
        """
        label = "☐ " + task.text
        if task.repeat:
            label += " · repeats " + task.repeat
        if task.due:
            if task.overdue(today):
                label += f" · due {task.due} (overdue)"
            elif task.due == today.isoformat():
                label += " · due today"
            else:
                label += f" · due {task.due}"
        return label + " · " + task.note_title

    def open_tasks(self, due_by: str | None = None):
        return gather(self.vault.search(workspace=self.workspace), due_by=due_by)

    def task_choices(self, found: list[Task], empty: str) -> list[tuple[str, str]]:
        if not found:
            self.notify(empty)
        today = date.today()
        return [(task.reference(), self.task_label(task, today)) for task in found]

    def show_tasks(self) -> None:
        if not self.save_current():
            return
        choices = self.task_choices(
            self.open_tasks(), "No open tasks in this workspace. Start a line with - [ ] in any note to add one.")
        if not choices:
            return
        self.push_screen(Palette(choices, f"Open tasks · {len(choices)}"), self.open_task)

    def show_tasks_due(self) -> None:
        """The same list narrowed to what is actually owed, which is the agenda question.

        `jotline tasks --due today` has answered it from the shell since tasks
        arrived; inside the app the only list was everything, at any date.
        """
        if not self.save_current():
            return
        today = date.today()
        choices = self.task_choices(
            self.open_tasks(due_by=today.isoformat()), f"Nothing is due by {today.isoformat()}. Open tasks lists the rest.")
        if not choices:
            return
        self.push_screen(Palette(choices, f"Due today or overdue · {len(choices)}"), self.open_task)

    @staticmethod
    def upcoming_day(due: str, today: date) -> str:
        """The day a task is due, as someone would say it this week."""
        days = (date.fromisoformat(due) - today).days
        if days < 0:
            return "Overdue " + ("1 day" if days == -1 else f"{-days} days")
        if days < 2:
            return ("Today", "Tomorrow")[days]
        return date.fromisoformat(due).strftime("%a %d %b").replace(" 0", " ")

    def show_tasks_upcoming(self) -> None:
        """What is owed now and what the next seven days hold, in date order.

        The due list answers "what is late"; this answers "what is coming", so
        a task due on Thursday is seen before Thursday.
        """
        if not self.save_current():
            return
        today = date.today()
        found = self.open_tasks(due_by=(today + timedelta(days=UPCOMING_DAYS)).isoformat())
        if not found:
            self.notify(f"Nothing is due in the next {UPCOMING_DAYS} days. Open tasks lists the rest.")
            return
        choices = [(task.reference(),
                    self.upcoming_day(task.due, today) + " · ☐ " + task.text
                    + (" · repeats " + task.repeat if task.repeat else "") + " · " + task.note_title)
                   for task in found]
        late = sum(task.overdue(today) for task in found)
        now = sum(task.due == today.isoformat() for task in found)
        self.push_screen(Palette(choices, f"Upcoming tasks · {late} overdue · {now} today · "
                                          f"{len(found) - late - now} in the next {UPCOMING_DAYS} days"),
                         self.open_task)

    def choose_task_to_tick(self) -> None:
        if not self.save_current():
            return
        notes = self.vault.search(workspace=self.workspace)
        tasks = gather(notes)
        choices = self.task_choices(tasks, "No open tasks in this workspace.")
        if not choices:
            return
        task_notes = {task.note_id for task in tasks}
        originals = {note.id: note.original for note in notes if note.id in task_notes}
        self.push_screen(Palette(choices, "Tick off a task"), lambda ref: self.tick_task(ref, originals))

    def tick_task(self, reference: str | None, originals: dict[str, str | None]) -> None:
        if not reference:
            return
        note_id, _, line = reference.rpartition(":")
        try:
            note = self.vault.read(note_id)
            if note.locked:
                self.prompt_unlock(then=lambda: self.tick_task(reference, originals))
                return
            checked = {}

            def check(body: str) -> str:
                checked["ticked"] = tick(body, int(line), True)
                return checked["ticked"].body

            note = self.vault.update_body(note_id, self.workspace, check, expected_original=originals[note_id])
        except (ConflictError, FileNotFoundError):
            self.vault.invalidate_cache()
            self.notify("The note changed on disk. No task was checked off.", severity="warning", timeout=10)
            self.choose_task_to_tick()
            return
        except (OSError, ValueError) as error:
            self.notify(failed("The task was not ticked", error, "Open the note and tick it there."),
                        severity="error", timeout=12)
            return
        if self.current.id == note_id:
            # load_id would see the same id and do nothing; the note in hand is
            # the one that changed.
            self.load(note)
        self.refresh_notes()
        ticked = checked["ticked"]
        self.notify("[x] " + ticked.task.text
                    + ("\n" + next_task_message(ticked.following) if ticked.following else ""))

    def open_task(self, reference: str | None) -> None:
        if not reference:
            return
        note_id, _, line = reference.rpartition(":")
        self.load_id(note_id)
        if self.current.id == note_id:
            editor = self.query_one("#editor", MarkdownEditor)
            editor.move_cursor((min(int(line), editor.document.line_count) - 1, 0), center=True)

    def prompt_export(self, fmt: str) -> None:
        self.capture_current_buffer()
        folder = Path.home() / "Documents"
        suggestion = (folder if folder.is_dir() else Path.home()) / suggested_name(self.current.title, fmt)
        self.push_screen(TextPrompt(f"Export as {FORMAT_NAMES[fmt]} · file to write", "Path of the new file",
                                    str(suggestion)),
                         lambda path: self.export_current(fmt, path) if path else None)

    def export_current(self, fmt: str, path: str) -> None:
        if not self.save_current(explicit=True):
            return
        title, body = self.current.title, self.current.body
        titles = self.vault.titles(self.workspace)
        target = Path(path).expanduser()
        self.notify(f"Exporting {FORMAT_NAMES[fmt]}…")

        def export() -> None:
            try:
                images = image_embedder(self.vault) if fmt != "markdown" and linked_names(body) else None
                written = write_export(target, export_bytes(title, body, fmt, titles, images))
                carried = carry_attachments(self.vault, body, fmt, written)
            except (OSError, ExportError) as error:
                self.call_from_thread(self.notify, failed("Export failed", error), severity="error", timeout=12)
            else:
                self.call_from_thread(self.notify, f"Exported to {written}" + (f" · {carried}" if carried else ""),
                                      timeout=10)

        self.run_worker(export, thread=True, group="export")

    PREVIEW_MAX_BLOCKS = 600
    PREVIEW_MAX_CELLS = 400
    PREVIEW_MAX_BYTES = 256 * 1024

    def preview_fits(self, body: str) -> bool:
        lines = body.splitlines()
        blocks = sum(1 for line in lines if line.strip())
        cells = sum(line.count("|") for line in lines)
        return (len(body.encode("utf-8")) <= self.PREVIEW_MAX_BYTES and blocks <= self.PREVIEW_MAX_BLOCKS
                and cells <= self.PREVIEW_MAX_CELLS)

    def note_titles(self) -> dict[str, str]:
        try:
            return self.vault.titles(self.workspace)
        except (OSError, ValueError):
            return {}

    def preview_markdown(self, body: str) -> str:
        return printable_markdown(body, self.note_titles() if "[[" in body else {}, followable=True)

    def action_preview(self) -> None:
        self.capture_current_buffer()
        body = self.current.body
        if not self.preview_fits(body):
            self.notify(f"Preview supports notes up to {self.PREVIEW_MAX_BYTES // 1024} KiB and "
                        f"{self.PREVIEW_MAX_BLOCKS} lines of content and {self.PREVIEW_MAX_CELLS} table separators. "
                        "You can still edit and save this note.",
                        severity="warning")
            return
        self.push_screen(MarkdownPreview(self.preview_markdown(body)))

    def action_live_preview(self) -> None:
        if not self.live_preview and self.compact_layout:
            self.notify("Side-by-side preview needs a terminal wider than 80 columns and taller than 24 rows; "
                        "showing the full preview instead.")
            self.action_preview()
            return
        self.live_preview = not self.live_preview
        self._live_preview_text = self._live_preview_ratio = None
        self.update_responsive_layout()
        self.query_one("#editor", MarkdownEditor).focus()

    def schedule_live_preview(self) -> None:
        if not self.live_preview_visible:
            return
        if self._live_preview_timer is not None:
            self._live_preview_timer.stop()
        self._live_preview_timer = self.set_timer(0.3, self.refresh_live_preview)

    def refresh_live_preview(self) -> None:
        self._live_preview_timer = None
        if not self.live_preview_visible or not self.is_running:
            return
        editor = self.query_one("#editor", MarkdownEditor)
        body = editor.text
        text = (self.preview_markdown(body) if self.preview_fits(body) else
                f"*Preview paused: this note is longer than {self.PREVIEW_MAX_BLOCKS} lines of content "
                f"or {self.PREVIEW_MAX_BYTES // 1024} KiB, or has more than {self.PREVIEW_MAX_CELLS} table separators. "
                "Editing and saving still work.*")
        ratio = editor.cursor_location[0] / max(1, editor.document.line_count - 1)
        changed = text != self._live_preview_text
        if not changed and ratio == self._live_preview_ratio:
            return
        self._live_preview_text, self._live_preview_ratio = text, ratio
        self.run_worker(self.render_live_preview(text if changed else None), group="live-preview")

    async def render_live_preview(self, text: str | None) -> None:
        async with self._live_preview_lock:
            if text is not None:
                await self.query_one("#live-markdown", Markdown).update(text)
            pane = self.query_one("#live-preview", VerticalScroll)
            self.call_after_refresh(lambda: pane.scroll_to(
                y=pane.max_scroll_y * (self._live_preview_ratio or 0.0), animate=False))

    def action_outline(self) -> None:
        from .outliner_ui import OutlinerScreen
        if isinstance(self.screen, OutlinerScreen) and not self.screen.flush():
            return
        editor = self.query_one("#editor", MarkdownEditor)
        found = heading_index(editor.text)
        if not found:
            self.notify("No headings yet. Start a line with # to add one.")
            return
        def picked(slug: str | None) -> None:
            heading = next((heading for heading in found if heading.slug == slug), None)
            if heading:
                self.jump_to_heading_row(heading.row)
            else:
                editor.focus()

        self.push_screen(Palette(heading_choices(found), "Table of contents · jump to heading"), picked)

    def jump_to_row(self, key: str | None) -> None:
        editor = self.query_one("#editor", MarkdownEditor)
        if key and key.isdigit() and int(key) < editor.document.line_count:
            editor.move_cursor((int(key), 0), center=True)
        editor.focus()
