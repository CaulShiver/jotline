"""Clip a web page from inside the app. The fetch runs off the UI thread; see clip.py for the rules."""
from __future__ import annotations

from urllib.parse import urlsplit

from .limits import EDIT_LIMIT_BYTES
from .messages import failed
from .modal import TextPrompt


class Clipping:
    """Bound onto Jotline; not inherited."""

    def clip_commands(self, Command):
        return [Command("clip", "Clip a web page into a new note…", self.prompt_clip)]

    def prompt_clip(self) -> None:
        self.push_screen(TextPrompt("Clip a web page", "https://… · fetched once, now, and saved as a new note"),
                         self.clip_address)

    def clip_address(self, address: str | None) -> None:
        if not address or not address.strip():
            return
        # Imported on use: the app starts without urllib or the HTML parser.
        from .clip import ClipError, checked_address
        try:
            address = checked_address(address)
        except ClipError as error:
            self.notify(str(error), severity="error", timeout=10)
            return
        self.notify(f"Fetching {urlsplit(address).hostname}…")
        self.run_worker(lambda: self.fetch_clip(address), thread=True, group="clip", exit_on_error=False)

    def fetch_clip(self, address: str) -> None:
        """Runs on a worker thread, so the editor keeps taking keys while the page loads."""
        from .clip import ClipError, fetch_page
        try:
            page = fetch_page(address)
        except ClipError as error:
            outcome, argument = self.clip_failed, str(error)
        else:
            outcome, argument = self.save_clip, page
        try:
            self.call_from_thread(outcome, argument)
        except RuntimeError:
            pass  # The app closed while the page was loading.

    def clip_failed(self, message: str) -> None:
        self.notify(message, severity="error", timeout=12)

    def save_clip(self, page) -> None:
        from .clip import note_body
        body = note_body(page)
        if len(body.encode("utf-8")) > EDIT_LIMIT_BYTES:
            self.notify("That page is too long to keep as one note. Nothing was clipped.", severity="error",
                        timeout=12)
            return
        note = self.new_note(body)
        try:
            self.vault.save(note)
        except (OSError, ValueError) as error:
            self.notify(failed("The page was fetched but the note was not saved", error), severity="error",
                        timeout=12)
            return
        self.refresh_notes()
        self.notify(self.shortcut_text(f"Clipped “{note.title}” to {note.collection}. Ctrl+O opens it."), timeout=8)
