"""Clip a web page into a note: fetch it once, on request, and keep its readable text as Markdown.

This is the only part of Jotline that opens a network connection, and it does
so only when the user names an address. Nothing here runs at start-up, in the
background or on a timer, and the request carries no cookie and nothing about
the vault. The page is treated as untrusted text: scripts, forms and frames
are dropped, control characters are removed, and anything that would read as
Jotline or Markdown syntax (a `#tag`, a `[[link]]`, a task box) is escaped so a
page cannot file itself, link itself or add tasks.

The converter is the standard library's HTML parser and nothing else. It keeps
headings, paragraphs, lists, quotes, code, links, tables and image captions,
and prefers the page's `<main>` or `<article>` when there is one.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from html.parser import HTMLParser
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, HTTPHandler, OpenerDirector, Request
from urllib.request import HTTPDefaultErrorHandler, HTTPErrorProcessor, ProxyHandler

from . import __version__
from .terminal import is_terminal_control

FETCH_LIMIT_BYTES = 5 * 1024 * 1024
FETCH_TIMEOUT_SECONDS = 15.0
MAX_REDIRECTS = 5
MAX_DEPTH = 200
# A region smaller than this is a teaser or a cookie notice, not the article.
MAIN_MIN_CHARACTERS = 200
USER_AGENT = f"jotline/{__version__} (note clipper; fetched once at the user's request)"

SKIPPED = frozenset({"script", "style", "noscript", "template", "svg", "math", "iframe", "object", "embed",
                     "canvas", "video", "audio", "nav", "footer", "aside", "form", "button", "select",
                     "textarea", "menu", "dialog", "head"})
VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
                  "track", "wbr"})
BLOCKS = frozenset({"p", "div", "section", "article", "main", "header", "figure", "figcaption", "address",
                    "details", "summary", "dl", "dt", "dd", "ul", "ol", "li", "table", "thead", "tbody",
                    "tfoot", "tr", "caption", "blockquote", "pre", "h1", "h2", "h3", "h4", "h5", "h6",
                    "body", "html", "center", "fieldset"})
HEADINGS = {f"h{level}": level for level in range(1, 7)}
WRAPS = {"strong": "**", "b": "**", "em": "*", "i": "*", "del": "~~", "s": "~~"}
BREAK = "\x00"

INLINE_SYNTAX = re.compile(r"([\\`*\[<]|#(?=\w))")
TITLE_SYNTAX = re.compile(r"(\[(?=\[)|(?<=\[)\[|(?<![\w#\\])#(?=\w))")
BLOCK_START = re.compile(r"#|>|[-+](?:\s|$)|={3,}\s*$|-{3,}\s*$")
ORDERED_START = re.compile(r"(\d{1,9})[.)](?:\s|$)")
ESCAPED = re.compile(r"\\([\\`*\[<#])")
CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([\w.:-]+)""", re.IGNORECASE)


class ClipError(ValueError):
    """Why nothing was clipped, in words for the person who asked."""


@dataclass(frozen=True)
class Page:
    url: str
    title: str
    markdown: str


def clean(text: str) -> str:
    """Text with terminal controls removed. Tabs and line breaks stay."""
    return "".join(character for character in text
                   if character in "\n\t" or not is_terminal_control(character))


def escape_text(text: str) -> str:
    """Page prose with the characters Markdown and Jotline would act on made literal."""
    return INLINE_SYNTAX.sub(r"\\\1", text)


def escape_line_start(line: str) -> str:
    """A line of prose that happens to begin like a heading, a quote, a list item or a rule."""
    if ordered := ORDERED_START.match(line):
        return ordered[1] + "\\" + line[ordered.end(1):]
    return "\\" + line if BLOCK_START.match(line) else line


def safe_url(base: str, href: str | None, *, schemes: tuple[str, ...] = ("http", "https", "mailto")) -> str:
    """An absolute address for a link, or empty when it is not one a note should carry."""
    if not href:
        return ""
    address = urljoin(base, "".join(href.split()))
    try:
        scheme = urlsplit(address).scheme
    except ValueError:
        return ""
    if scheme not in schemes or any(is_terminal_control(character) for character in address):
        return ""
    return address


def link_target(address: str) -> str:
    return f"<{address}>" if any(character in address for character in "() <>") else address


class _Markdown(HTMLParser):
    """Collects blocks of Markdown; `document` joins them."""

    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.title = ""
        self.first_heading = ""
        # (text, group): blocks that share a group, a list or a table, sit on adjacent lines.
        self.blocks: list[tuple[str, object]] = []
        self.regions: list[tuple[str, int, int]] = []
        self.region_starts: list[tuple[str, int]] = []
        self.inline: list[list[str]] = [[]]
        self.open: list[tuple[str, dict]] = []
        self.skip_depth = 0
        self.skip_root = ""
        self.in_title = False
        self.pre: list[str] | None = None
        self.lists: list[dict] = []
        self.quotes = 0
        self.table: dict | None = None
        self.heading = 0

    # Inline text

    def text(self, fragments: list[str]) -> str:
        """Fragments as one run: source whitespace collapses, a <br> stays a line break."""
        joined = re.sub(r"[ \t\r\n\f\v]+", " ", "".join(fragments))
        return re.sub(r" ?" + BREAK + " ?", "\n", joined).strip(" ")

    def flush(self) -> None:
        """Close the paragraph being collected and file it under the list, quote or table it is in."""
        fragments, self.inline[0] = self.inline[0], []
        if len(self.inline) > 1:
            # An unclosed inline element; its text still belongs to this block.
            for pending in self.inline[1:]:
                fragments.extend(pending)
            del self.inline[1:]
        text = self.text(fragments).strip("\n")
        if text:
            self.add(text, heading=self.heading)

    def add(self, text: str, *, heading: int = 0, raw: bool = False) -> None:
        group = None
        if heading:
            if not self.first_heading:
                self.first_heading = text
            text = "#" * heading + " " + text.replace("\n", " ")
        elif not raw:
            text = "\n".join(escape_line_start(line) for line in text.split("\n"))
        if self.lists:
            item = self.lists[-1]
            # Nested text lines up under the text of its parent item, which is what makes it nested.
            indent = "".join(" " * len(outer["marker"]) for outer in self.lists[:-1])
            hang = indent + " " * len(item["marker"])
            lead = hang
            if not item["marked"]:
                item["marked"] = True
                lead = indent + item["marker"]
            text = lead + text.replace("\n", "\n" + hang)
            group = self.lists[0]["group"]
        if self.quotes:
            text = "\n".join((">" * self.quotes + " " + line).rstrip() for line in text.split("\n"))
        self.blocks.append((text, group))

    # Parser events

    def handle_starttag(self, tag: str, attributes) -> None:
        attrs = {name: value or "" for name, value in attributes}
        if tag == "title" and (not self.skip_depth or self.skip_root == "head"):
            self.in_title = True
        if self.skip_depth:
            if tag not in VOID:
                self.skip_depth += 1
            return
        hidden = "hidden" in attrs or attrs.get("aria-hidden", "").casefold() == "true"
        if tag in SKIPPED or (hidden and tag not in VOID) or len(self.open) >= MAX_DEPTH:
            if tag not in VOID:
                self.skip_depth, self.skip_root = 1, tag
            return
        if tag not in VOID:
            self.open.append((tag, attrs))
        if self.pre is not None:
            if tag == "br":
                self.pre.append("\n")
            return
        if tag in BLOCKS or tag == "hr":
            self.flush()
        if tag in ("main", "article") or attrs.get("role") == "main":
            kind = "article" if tag == "article" else "main"
            if not any(open_kind == kind for open_kind, _ in self.region_starts):
                self.region_starts.append((kind, len(self.blocks)))
                attrs["region"] = kind
        if tag in HEADINGS:
            self.heading = HEADINGS[tag]
        elif tag == "br":
            self.inline[-1].append(BREAK)
        elif tag == "hr":
            self.add("---", raw=True)
        elif tag in ("ul", "ol"):
            start = attrs.get("start", "")
            self.lists.append({"ordered": tag == "ol", "next": int(start) if start.isdigit() else 1,
                               "marker": "- ", "marked": True,
                               "group": self.lists[0]["group"] if self.lists else object()})
        elif tag == "li":
            if not self.lists:
                self.lists.append({"ordered": False, "next": 1, "marker": "- ", "marked": True,
                                   "group": object(), "implied": True})
            item = self.lists[-1]
            item["marker"] = f"{item['next']}. " if item["ordered"] else "- "
            item["next"] += 1
            item["marked"] = False
        elif tag == "blockquote":
            self.quotes += 1
        elif tag == "pre":
            self.pre = []
        elif tag == "table":
            self.table = {"group": object(), "rows": 0, "cells": None}
        elif tag == "tr" and self.table is not None:
            self.table["cells"] = []
        elif tag in ("td", "th", "a", "code") or tag in WRAPS:
            self.inline.append([])
        elif tag == "img":
            alt, source = " ".join(attrs.get("alt", "").split()), safe_url(self.base, attrs.get("src"),
                                                                            schemes=("http", "https"))
            if alt and source:
                self.inline[-1].append(f"![{escape_text(alt)}]({link_target(source)})")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if tag in VOID:
            return
        if self.skip_depth:
            self.skip_depth -= 1
            return
        if not any(open_tag == tag for open_tag, _ in self.open):
            return  # A stray end tag closes nothing.
        # Close anything left open inside it, innermost first, as a browser would.
        while self.open:
            open_tag, attrs = self.open.pop()
            self.close_tag(open_tag, attrs)
            if open_tag == tag:
                break

    def open_tags(self, name: str) -> bool:
        return any(tag == name for tag, _ in self.open)

    def close_tag(self, tag: str, attrs: dict) -> None:
        if tag == "pre":
            code, self.pre = "".join(self.pre or []).strip("\n"), None
            if code.strip():
                fence = "```"
                while fence in code:
                    fence += "`"
                self.add(fence + "\n" + code + "\n" + fence, raw=True)
            return
        if self.pre is not None:
            return
        if tag in ("td", "th", "a", "code") or tag in WRAPS:
            fragments = self.inline.pop() if len(self.inline) > 1 else []
            raw = "".join(fragments)
            text = self.text(fragments)
            lead = " " if raw[:1].isspace() else ""
            tail = " " if raw[-1:].isspace() else ""
            if tag in ("td", "th"):
                if self.table is not None and self.table["cells"] is not None:
                    self.table["cells"].append(text.replace("\n", " ").replace("|", "\\|"))
                else:
                    self.inline[-1].append(lead + text + tail)
                return
            if not text:
                self.inline[-1].append(lead or tail)
                return
            if tag == "a":
                address = safe_url(self.base, attrs.get("href"))
                label = text.replace("\n", " ")
                if address and not label.startswith("!["):
                    text = f"[{label.replace(']', chr(92) + ']')}]({link_target(address)})"
            elif tag == "code":
                marks = "``" if "`" in text else "`"
                text = marks + (" " if text.startswith("`") or text.endswith("`") else "") \
                    + text.replace("\n", " ") \
                    + (" " if text.startswith("`") or text.endswith("`") else "") + marks
            else:
                text = WRAPS[tag] + text + WRAPS[tag]
            self.inline[-1].append(lead + text + tail)
            return
        if tag in BLOCKS:
            self.flush()
        if tag in HEADINGS:
            self.heading = 0
        elif tag in ("ul", "ol") and self.lists and not self.lists[-1].get("implied"):
            self.lists.pop()
        elif tag == "li" and self.lists:
            self.lists[-1]["marked"] = True
            if self.lists[-1].get("implied"):
                self.lists.pop()
        elif tag == "blockquote":
            self.quotes = max(self.quotes - 1, 0)
        elif tag == "tr" and self.table is not None and self.table["cells"]:
            cells, self.table["cells"] = self.table["cells"], None
            if any(cells):
                self.blocks.append(("| " + " | ".join(cells) + " |", self.table["group"]))
                self.table["rows"] += 1
                if self.table["rows"] == 1:
                    self.blocks.append(("|" + " --- |" * len(cells), self.table["group"]))
        elif tag == "table":
            self.table = None
        if region := attrs.get("region"):
            for index in range(len(self.region_starts) - 1, -1, -1):
                if self.region_starts[index][0] == region:
                    self.regions.append((region, self.region_starts.pop(index)[1], len(self.blocks)))
                    break

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title += data
        if self.skip_depth:
            return
        if self.pre is not None:
            self.pre.append(data)
        elif self.open_tags("code"):
            self.inline[-1].append(data)
        else:
            self.inline[-1].append(escape_text(data))

    def document(self) -> str:
        while self.open:
            self.close_tag(*self.open.pop())
        self.flush()
        for kind, start in self.region_starts:
            self.regions.append((kind, start, len(self.blocks)))
        chosen = self.blocks
        for kind in ("main", "article"):
            region = [block for found, start, end in sorted(self.regions, key=lambda item: item[1])
                      if found == kind for block in self.blocks[start:end]]
            if sum(len(text) for text, _ in region) >= MAIN_MIN_CHARACTERS:
                chosen = region
                break
        pieces: list[str] = []
        previous: object = None
        for text, group in chosen:
            if pieces:
                pieces.append("\n" if group is not None and group is previous else "\n\n")
            pieces.append(text)
            previous = group
        return "".join(pieces)


def html_to_markdown(html: str, base: str = "") -> tuple[str, str]:
    """(title, Markdown) for a page. The title is empty when the page gives none."""
    parser = _Markdown(base)
    parser.feed(clean(html))
    parser.close()
    markdown = parser.document()
    title = " ".join(parser.title.split()) or " ".join(ESCAPED.sub(r"\1", parser.first_heading).split())
    return title, markdown


class _Redirects(HTTPRedirectHandler):
    max_redirections = MAX_REDIRECTS

    def redirect_request(self, request, response, code, message, headers, new_url):
        if urlsplit(new_url).scheme not in ("http", "https"):
            raise ClipError("That address redirects to something that is not a web page, or redirects too "
                            "many times. Nothing was clipped.")
        return super().redirect_request(request, response, code, message, headers, new_url)


def web_opener() -> OpenerDirector:
    """HTTP and HTTPS only. The default opener would also follow file: and ftp: addresses.

    A proxy named in the environment (HTTPS_PROXY, NO_PROXY) is used, as other command line tools do.
    """
    opener = OpenerDirector()
    for handler in (ProxyHandler(), HTTPHandler(), HTTPSHandler(), _Redirects(), HTTPDefaultErrorHandler(),
                    HTTPErrorProcessor()):
        opener.add_handler(handler)
    return opener


def checked_address(address: str) -> str:
    address = address.strip()
    if address and "://" not in address and not address.startswith(("mailto:", "file:", "javascript:", "data:")):
        address = "https://" + address
    try:
        parts = urlsplit(address)
    except ValueError:
        parts = None
    if (parts is None or parts.scheme not in ("http", "https") or not parts.hostname
            or any(character.isspace() or is_terminal_control(character) for character in address)):
        raise ClipError("Give a web address that starts with http:// or https://")
    return address


def decoded(raw: bytes, declared: str | None) -> str:
    sniffed = CHARSET.search(raw[:4096])
    for name in (declared, sniffed[1].decode("ascii", "replace") if sniffed else None, "utf-8"):
        if not name:
            continue
        try:
            return raw.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "replace")


def fetch_page(address: str, *, opener: OpenerDirector | None = None,
               timeout: float = FETCH_TIMEOUT_SECONDS) -> Page:
    """Fetch one address and return its readable text. Raises ClipError saying what went wrong."""
    address = checked_address(address)
    host = urlsplit(address).hostname
    request = Request(address, headers={"User-Agent": USER_AGENT,
                                        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.8"})
    try:
        with (opener or web_opener()).open(request, timeout=timeout) as response:
            final = response.geturl() or address
            kind = response.headers.get_content_type()
            if kind not in ("text/html", "application/xhtml+xml", "text/plain"):
                raise ClipError(f"{host} sent {kind}, not a web page. Nothing was clipped.")
            raw = response.read(FETCH_LIMIT_BYTES + 1)
            charset = response.headers.get_content_charset()
    except ClipError:
        raise
    except HTTPError as error:
        if 300 <= error.code < 400:
            # urllib refuses a redirect to file: and the like, and one that loops, before asking the handler.
            raise ClipError(f"{host} redirects to something that is not a web page, or redirects too many "
                            "times. Nothing was clipped.") from None
        raise ClipError(f"{host} answered {error.code} {error.reason}. Nothing was clipped.") from None
    except URLError as error:
        raise ClipError(f"Could not reach {host}: {error.reason}. Nothing was clipped.") from None
    except (OSError, ValueError) as error:
        raise ClipError(f"Could not read {host}: {error}. Nothing was clipped.") from None
    if len(raw) > FETCH_LIMIT_BYTES:
        raise ClipError(f"That page is larger than {FETCH_LIMIT_BYTES // (1024 * 1024)} MB. Nothing was clipped.")
    text = decoded(raw, charset)
    final = final if urlsplit(final).scheme in ("http", "https") else address
    if kind == "text/plain":
        title, markdown = "", "\n".join(escape_line_start(escape_text(line.rstrip()))
                                        for line in clean(text.replace("\r\n", "\n")).split("\n"))
    else:
        title, markdown = html_to_markdown(text, final)
    if not markdown.strip():
        raise ClipError(f"{host} sent a page with no readable text. It may need a browser to load. "
                        "Nothing was clipped.")
    return Page(final, title or host or "Clipped page", markdown.strip("\n"))


def note_body(page: Page, comment: str = "", *, today: date | None = None) -> str:
    """The note a clip becomes: title, where and when it came from, your comment, then the text."""
    # A title is shown as written, so only what would file or link the note is escaped.
    title = TITLE_SYNTAX.sub(r"\\\1", " ".join(clean(page.title).split())) or "Clipped page"
    lines = [f"# {title}", "", f"Source: <{page.url}>", f"Clipped: {(today or date.today()).isoformat()}", ""]
    if comment.strip():
        lines += [comment.strip(), ""]
    return "\n".join(lines) + "\n" + page.markdown + "\n"
