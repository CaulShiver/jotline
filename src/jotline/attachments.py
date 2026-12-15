"""Files kept beside the notes: copied into the vault's ``attachments`` folder and linked from Markdown.

An attachment is a copy. Jotline reads the file you name once, stores it as
``attachments/<name>-<hash>.<ext>`` and never changes or deletes it afterwards.
The hash is of the file's content, so attaching the same file twice stores it
once and two different files can never take each other's name. Notes link to
it with ordinary Markdown, ``![label](attachments/name.png)`` for an image and
``[label](attachments/name.pdf)`` for anything else, which other Markdown
editors and sync tools read without knowing about Jotline.

Attachments are not encrypted, are not searched and have no history.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import unicodedata
from urllib.parse import unquote, urlsplit

from .filesystem import create_private_temp, fs as os, publish_new, unlink_quietly

FOLDER = "attachments"
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
MAX_ATTACHMENT_ENTRIES = 10_000
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".avif", ".heic", ".tif",
                            ".tiff"})
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
               ".webp": "image/webp", ".svg": "image/svg+xml", ".bmp": "image/bmp", ".avif": "image/avif"}
# What a stored name may be. Nothing here needs quoting in Markdown, a shell or a URL.
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,159}")
SUFFIX = re.compile(r"\.[a-z0-9]{1,10}")
LINK = re.compile(r"(?P<image>!?)\[(?P<label>[^\]\n]*)\]\(<?" + FOLDER + r"/(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)>?"
                  r"(?:[ \t]+\"[^\"\n]*\")?\)")
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
CLIPBOARD_TIMEOUT_SECONDS = 5


class AttachmentError(ValueError):
    """Why nothing was attached, in words for the person who asked."""


@dataclass(frozen=True)
class Attachment:
    name: str
    size: int

    @property
    def relative(self) -> str:
        return f"{FOLDER}/{self.name}"

    @property
    def is_image(self) -> bool:
        return Path(self.name).suffix.lower() in IMAGE_SUFFIXES

    def as_dict(self) -> dict[str, object]:
        return {"name": self.name, "path": self.relative, "bytes": self.size, "image": self.is_image}


def readable_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def stored_name(filename: str, digest: str) -> str:
    """``Team Photo (2).PNG`` becomes ``Team-Photo-2-1a2b3c4d5e.png``."""
    path = Path(filename.replace("\\", "/").rsplit("/", 1)[-1])
    suffix = path.suffix.lower()
    if not SUFFIX.fullmatch(suffix):
        suffix = ""
    plain = unicodedata.normalize("NFKD", path.name[:-len(path.suffix)] if path.suffix else path.name)
    stem = re.sub(r"[^A-Za-z0-9]+", "-", plain.encode("ascii", "ignore").decode("ascii")).strip("-")[:60].strip("-")
    return f"{stem or 'file'}-{digest[:10]}{suffix}"


def label_for(filename: str) -> str:
    """Link text: the file's own name, with whatever would end the label or start other syntax removed."""
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(character for character in name if character.isprintable())
    return re.sub(r"[\[\]\\`*_<>#|]", " ", name).strip() or "attachment"


def markdown_link(attachment: Attachment, label: str = "") -> str:
    label = label_for(label or attachment.name)
    return f"{'!' if attachment.is_image else ''}[{label}]({attachment.relative})"


def linked_names(body: str) -> list[str]:
    """Attachment names a note links to, in order, each once."""
    return list(dict.fromkeys(match["name"] for match in LINK.finditer(body) if NAME.fullmatch(match["name"])))


@contextmanager
def _folder(vault, *, create: bool):
    root = os.open(vault.path, DIRECTORY)
    try:
        if create:
            try:
                os.mkdir(FOLDER, 0o700, dir_fd=root)
                os.fsync(root)
            except FileExistsError:
                pass
        try:
            folder = os.open(FOLDER, DIRECTORY, dir_fd=root)
        except OSError as error:
            if isinstance(error, FileNotFoundError):
                raise
            raise AttachmentError(f"The vault's {FOLDER} entry is not a plain folder, so nothing can be kept "
                                  f"there ({error.strerror or error}).") from None
        try:
            yield folder
        finally:
            os.close(folder)
    finally:
        os.close(root)


def store_bytes(vault, data: bytes, filename: str) -> Attachment:
    """Keep these bytes as an attachment and say what it is called. The same bytes are stored once."""
    if not data:
        raise AttachmentError("That file is empty. Nothing was attached.")
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise AttachmentError(f"That file is {readable_size(len(data))}; attachments can be at most "
                              f"{readable_size(MAX_ATTACHMENT_BYTES)}. Nothing was attached.")
    name = stored_name(filename, hashlib.sha256(data).hexdigest())
    with vault.write_lock(), _folder(vault, create=True) as folder:
        try:
            info = os.stat(name, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            info = None
        if info is not None:
            # The name carries the content's hash, so a regular file of this name and size is this file.
            if stat.S_ISREG(info.st_mode) and info.st_size == len(data):
                return Attachment(name, len(data))
            raise AttachmentError(f"{FOLDER}/{name} exists and is not this file. Nothing was attached.")
        descriptor, temporary = create_private_temp(folder, ".attaching-")
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            publish_new(folder, temporary, name)
            os.fsync(folder)
        finally:
            unlink_quietly(folder, temporary)
    return Attachment(name, len(data))


def _regular_bytes(descriptor: int, limit: int) -> bytes | None:
    """Read an open file and close it. None when it is not a plain file or holds more than ``limit``."""
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            return None
        data = bytearray()
        while len(data) <= limit and (chunk := os.read(descriptor, min(1024 * 1024, limit + 1 - len(data)))):
            data.extend(chunk)
        return bytes(data) if len(data) <= limit else None
    finally:
        os.close(descriptor)


def read_source(source: Path) -> bytes:
    """The bytes of a file the user named. A folder, a device or anything over the limit is refused."""
    try:
        descriptor = os.open(source, os.O_RDONLY | os.O_NONBLOCK)
        info = os.fstat(descriptor)
    except OSError as error:
        raise AttachmentError(f"Could not read {source}: {error.strerror or error}. Nothing was attached.") from None
    if stat.S_ISDIR(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ATTACHMENT_BYTES:
        os.close(descriptor)
        if stat.S_ISDIR(info.st_mode):
            raise AttachmentError(f"{source} is a folder. Attach the files in it one at a time.")
        if not stat.S_ISREG(info.st_mode):
            raise AttachmentError(f"{source} is not a regular file. Nothing was attached.")
        raise AttachmentError(f"{source.name} is {readable_size(info.st_size)}; attachments can be at most "
                              f"{readable_size(MAX_ATTACHMENT_BYTES)}. Nothing was attached.")
    try:
        data = _regular_bytes(descriptor, MAX_ATTACHMENT_BYTES)
    except OSError as error:
        raise AttachmentError(f"Could not read {source}: {error.strerror or error}. Nothing was attached.") from None
    if data is None:
        raise AttachmentError(f"{source.name} grew past {readable_size(MAX_ATTACHMENT_BYTES)} while it was being "
                              "read. Nothing was attached.")
    return data


def attach_file(vault, source: Path) -> Attachment:
    """Copy one file into the vault. A file already in the attachments folder is linked, not copied again."""
    source = source.expanduser()
    try:
        inside = source.resolve().parent == (vault.path / FOLDER).resolve() and NAME.fullmatch(source.name)
    except OSError:
        inside = False
    if inside:
        try:
            info = source.lstat()
        except OSError as error:
            raise AttachmentError(f"Could not read {source}: {error.strerror or error}.") from None
        if stat.S_ISREG(info.st_mode):
            return Attachment(source.name, info.st_size)
    return store_bytes(vault, read_source(source), source.name)


def attachment_path(vault, name: str) -> Path:
    if not NAME.fullmatch(name):
        raise AttachmentError(f"{name!r} is not an attachment name.")
    return vault.path / FOLDER / name


def read_attachment(vault, name: str, limit: int = MAX_ATTACHMENT_BYTES) -> bytes | None:
    """An attachment's bytes, or None when it is missing, too large or not a plain file."""
    if not NAME.fullmatch(name):
        return None
    try:
        with _folder(vault, create=False) as folder:
            return _regular_bytes(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder), limit)
    except (OSError, AttachmentError):
        return None


def listed(vault, warnings: list[str] | None = None) -> list[Attachment]:
    """Every attachment in the vault, by name. Other things in the folder are left out."""
    found = []
    try:
        with _folder(vault, create=False) as folder, os.scandir(folder) as entries:
            for index, entry in enumerate(entries):
                if index >= MAX_ATTACHMENT_ENTRIES:
                    if warnings is not None:
                        warnings.append(f"attachments: stopped after {MAX_ATTACHMENT_ENTRIES} entries; "
                                        "results are incomplete")
                    break
                if not NAME.fullmatch(entry.name):
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISREG(info.st_mode):
                    found.append(Attachment(entry.name, info.st_size))
    except FileNotFoundError:
        return []
    except (OSError, AttachmentError) as error:
        if warnings is not None:
            warnings.append(f"attachments: {error}")
        return []
    return sorted(found, key=lambda attachment: (attachment.name.lower(), attachment.name))


def usage(notes) -> dict[str, list]:
    """Which notes link to each attachment name. Sealed notes cannot be read, so they count for nothing."""
    used: dict[str, list] = {}
    for note in notes:
        for name in linked_names(note.body):
            used.setdefault(name, []).append(note)
    return used


def pasted_path(text: str) -> Path | None:
    """The file a pasted or dropped path names, or None when the text is anything else.

    Terminals paste a dropped file as its path: bare, quoted, with spaces
    escaped, or as a ``file://`` address. Only one absolute path to a file that
    exists counts, so ordinary pasted text is never mistaken for one.
    """
    text = text.strip()
    if not text or "\n" in text or "\r" in text or len(text) > 4096:
        return None
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        text = text[1:-1]
    elif text.startswith("file://"):
        parts = urlsplit(text)
        if parts.netloc not in ("", "localhost"):
            return None
        text = unquote(parts.path)
    else:
        text = re.sub(r"\\(.)", r"\1", text)
    if not text.startswith(("/", "~/")):
        return None
    try:
        path = Path(text).expanduser()
        return path if path.is_file() else None
    except (OSError, ValueError, RuntimeError):
        return None


def clipboard_image_commands(platform: str | None = None) -> list[list[str]]:
    """Commands that write the clipboard's image to stdout as PNG, best first, for the tools installed."""
    target = sys.platform if platform is None else platform
    commands: list[list[str]] = []
    if target == "darwin":
        if tool := shutil.which("pngpaste"):
            commands.append([tool, "-"])
        if tool := shutil.which("osascript"):
            # AppleScript has no binary stdout, so the PNG is written out as hex and decoded here.
            commands.append([tool, "-e", "the clipboard as «class PNGf»"])
    elif target.startswith("linux"):
        wayland = [[tool, "--no-newline", "--type", "image/png"]] if (tool := shutil.which("wl-paste")) else []
        x11 = ([[tool, "-selection", "clipboard", "-target", "image/png", "-out"]]
               if (tool := shutil.which("xclip")) else [])
        commands.extend(wayland + x11 if os.environ.get("WAYLAND_DISPLAY") else x11 + wayland)
    return commands


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
APPLESCRIPT_PNG = re.compile(rb"\xc2\xabdata PNGf([0-9A-Fa-f]+)\xc2\xbb")


def clipboard_image() -> bytes:
    """The image on the system clipboard as PNG bytes. Raises AttachmentError saying what is missing."""
    from .environment import child_environment

    commands = clipboard_image_commands()
    if not commands:
        tools = "pngpaste" if sys.platform == "darwin" else "wl-paste (Wayland) or xclip (X11)"
        raise AttachmentError(f"Reading an image from the clipboard needs {tools}. Save the image to a file and "
                              "attach that instead.")
    for command in commands:
        try:
            result = subprocess.run(command, capture_output=True, timeout=CLIPBOARD_TIMEOUT_SECONDS,
                                    env=child_environment(), stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            continue
        data = result.stdout
        if match := APPLESCRIPT_PNG.search(data):
            data = bytes.fromhex(match[1].decode("ascii"))
        if result.returncode == 0 and data.startswith(PNG_MAGIC):
            if len(data) > MAX_ATTACHMENT_BYTES:
                raise AttachmentError(f"The image on the clipboard is {readable_size(len(data))}; attachments can "
                                      f"be at most {readable_size(MAX_ATTACHMENT_BYTES)}.")
            return data
    raise AttachmentError("There is no image on the clipboard.")


def opener_command(platform: str | None = None) -> list[str] | None:
    target = sys.platform if platform is None else platform
    tool = shutil.which("open") if target == "darwin" else shutil.which("xdg-open")
    return [tool] if tool else None


def open_attachment(vault, name: str) -> None:
    """Hand an attachment to the desktop's default program for it."""
    from .environment import child_environment

    path = attachment_path(vault, name)
    try:
        regular = stat.S_ISREG(path.lstat().st_mode)
    except OSError:
        regular = False
    if not regular:
        raise AttachmentError(f"{FOLDER}/{name} is missing from the vault.")
    command = opener_command()
    if command is None:
        raise AttachmentError(f"No program to open files was found. The file is at {path}")
    try:
        subprocess.Popen([*command, str(path)], env=child_environment(), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as error:
        raise AttachmentError(f"Could not open {path}: {error.strerror or error}") from None


def copy_into(vault, names: list[str], destination: Path) -> tuple[int, list[str]]:
    """Copy these attachments into ``destination/attachments`` for an export. Existing files are kept.

    Returns how many are now there and the names that could not be copied.
    """
    copied, missing = 0, []
    folder = destination / FOLDER
    for name in names:
        data = read_attachment(vault, name)
        if data is None:
            missing.append(name)
            continue
        target = folder / name
        try:
            folder.mkdir(mode=0o700, exist_ok=True)
            if os.path.lexists(target):
                if target.is_file() and not target.is_symlink() and target.stat().st_size == len(data):
                    copied += 1
                else:
                    missing.append(name)
                continue
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with open(descriptor, "wb") as stream:
                stream.write(data)
            copied += 1
        except OSError:
            missing.append(name)
    return copied, missing
