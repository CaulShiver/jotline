"""Attach files to the open note from inside the app. See attachments.py for what an attachment is."""
from __future__ import annotations

from pathlib import Path

from .messages import failed
from .modal import Palette, TextPrompt


class Attaching:
    """Bound onto Jotline; not inherited."""

    def attach_commands(self, Command):
        return [
            Command("attach", "Attach a file to this note…", self.prompt_attach),
            Command("attach-clipboard", "Attach the image on the clipboard", self.attach_clipboard_image),
            Command("attachments", "Attachments in this note · open one", self.show_attachments),
        ]

    def can_attach(self) -> bool:
        if self.current.locked or self.editing_surface().read_only:
            self.notify("This note cannot be changed right now, so nothing can be attached to it.",
                        severity="warning")
            return False
        return True

    def prompt_attach(self) -> None:
        if self.can_attach():
            self.push_screen(TextPrompt("Attach a file", "Path of the file · a copy is kept in the vault"),
                             self.attach_named)

    def attach_named(self, text: str | None) -> None:
        if not text or not text.strip():
            return
        from .attachments import pasted_path
        self.attach_path(pasted_path(text) or Path(text.strip()).expanduser())

    def attach_path(self, path: Path) -> bool:
        """Copy the file into the vault and link it at the cursor. True when the link went in."""
        from .attachments import AttachmentError, attach_file
        try:
            attachment = attach_file(self.vault, path)
        except (AttachmentError, OSError) as error:
            self.notify(failed("Could not attach that file", error), severity="error", timeout=10)
            return False
        return self.link_attachment(attachment, path.name)

    def link_attachment(self, attachment, label: str) -> bool:
        from .attachments import markdown_link, readable_size
        if not self.insert_editor_text(markdown_link(attachment, label)):
            return False
        self.editing_surface().focus()
        sealed = " The note is encrypted; the attachment is not." if self.current.encrypted else ""
        self.notify(f"Attached {label} ({readable_size(attachment.size)}) as {attachment.relative}.{sealed}",
                    severity="warning" if sealed else "information", timeout=8)
        return True

    def attach_pasted(self, text: str) -> bool:
        """The editor asks this before pasting. True when the paste was an image file's path and was attached."""
        if not self.settings.attach_pasted_images or len(text) > 4096:
            return False
        from .attachments import IMAGE_SUFFIXES, pasted_path
        path = pasted_path(text)
        if path is None or path.suffix.lower() not in IMAGE_SUFFIXES or self.current.locked:
            return False
        return self.attach_path(path)

    def attach_clipboard_image(self) -> None:
        if not self.can_attach():
            return
        from datetime import datetime

        from .attachments import AttachmentError, clipboard_image, store_bytes
        label = f"Pasted image {datetime.now():%Y-%m-%d %H%M}.png"
        try:
            attachment = store_bytes(self.vault, clipboard_image(), label)
        except (AttachmentError, OSError) as error:
            self.notify(str(error), severity="error", timeout=10)
            return
        self.link_attachment(attachment, label)

    def show_attachments(self) -> None:
        from .attachments import linked_names, listed, readable_size
        names = linked_names(self.editing_surface().text if not self.current.locked else "")
        if not names:
            self.notify(self.shortcut_text("No attachments in this note. Ctrl+P → Attach a file… adds one."))
            return
        sizes = {attachment.name: attachment.size for attachment in listed(self.vault)}
        choices = [(name, f"{name} · {readable_size(sizes[name]) if name in sizes else 'missing from the vault'}")
                   for name in names]
        self.push_screen(Palette(choices, "Attachments in this note",
                                 help="Type to filter · ↑↓ choose · Enter open with the default program · Esc cancel"),
                         self.open_attachment_named)

    def open_attachment_named(self, name: str | None) -> None:
        if not name:
            return
        from .attachments import AttachmentError, open_attachment
        try:
            open_attachment(self.vault, name)
        except AttachmentError as error:
            self.notify(str(error), severity="error", timeout=10)
        else:
            self.notify(f"Opening {name}")
