"""Visible note connections: panel, follow, and create-from-broken-[[link]]."""
from __future__ import annotations

from textual import events
from textual.widgets import Static

from .headings import resolve_heading
from .links import (
    MENTION_MIN_LENGTH,
    LinkRef,
    Mention,
    connection_mark,
    incoming_refs,
    index_link_targets,
    link_mention,
    outgoing_refs,
    stabilize_wiki_target,
    unlinked_mentions,
    wiki_link_at,
)
from .messages import failed, key_name
from .modal import Palette
from .store import ConflictError, wiki_link


class ConnectionsBar(Static):
    """Clickable summary of incoming and outgoing note links."""

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.app.action_backlinks()


class Connections:
    """Bound onto Jotline; not inherited."""

    def connect_commands(self, Command):
        return [
            Command("link", "Insert note link", lambda: self.select_related_note("link"),
                    group="everyday"),
            Command("follow", "Follow a link in this note", self.action_follow, "follow_link", group="everyday"),
            Command("backlinks", "Show connections", self.action_backlinks, "backlinks",
                    group="everyday"),
            Command("mentions", "Unlinked mentions of this note", self.show_mentions),
        ]

    def cached_workspace_notes(self, notes=None, *, refresh: bool = False):
        if notes is not None or refresh or self._link_notes is None or self._link_workspace != self.workspace:
            snapshot = self.vault.notes() if notes is None else notes
            self._link_notes = self.vault.workspace_notes(self.workspace, notes=snapshot)
            self._link_workspace = self.workspace
            self._link_targets = None
            self._incoming_for = ""
        return self._link_notes

    def cached_link_targets(self):
        notes = self.cached_workspace_notes()
        if self._link_targets is None:
            self._link_targets = index_link_targets(notes)
        return self._link_targets

    def current_outgoing(self):
        if self.current.locked:
            return []
        try:
            body = self.editor().text
        except Exception:
            body = self.current.body
        if "[[" not in body:
            return []
        return outgoing_refs(body, self.cached_workspace_notes(), target_index=self.cached_link_targets())

    def current_incoming(self, *, refresh: bool = False):
        notes = self.cached_workspace_notes(refresh=refresh)
        if refresh or self._incoming_for != self.current.id:
            self._incoming = incoming_refs(self.current, notes)
            self._incoming_for = self.current.id
        return self._incoming

    def connection_counts(self) -> str:
        if self.current.locked:
            return "locked · unlock to see its links"
        incoming = self.current_incoming()
        outgoing = self.current_outgoing()
        broken = sum(item.status == "broken" for item in outgoing)
        text = f"←{len(incoming)} →{len(outgoing)}"
        if broken:
            text += f" · {broken} broken"
        return text

    def connections(self, notes=None, *, refresh: bool = False) -> None:
        if notes is not None:
            self.cached_workspace_notes(notes, refresh=True)
        incoming = self.current_incoming(refresh=refresh)
        outgoing = self.current_outgoing()
        if self.current.locked:
            line = "Encrypted note (locked). Unlock to see its outgoing links."
        elif not incoming and not outgoing:
            line = self.shortcut_text("No links yet. Type [[ to link another note, or ctrl+p → Insert note link")
        else:
            broken = [item for item in outgoing if item.status == "broken"]
            titles = [item.title for item in incoming[:3] if item.title]
            line = f"← {len(incoming)}  → {len(outgoing)}"
            if titles:
                line += "  " + " · ".join(titles)
            if broken:
                line += f"  ·  {len(broken)} broken"
            backlinks_key = self.settings.effective_hotkeys.get("backlinks") or "alt+k"
            line += f"  ·  {key_name(backlinks_key)} connections"
        self._connections_quiet = not (self.current.locked or incoming or outgoing)
        self.query_one("#connections", Static).update(line)
        self.query_one("#connections").set_class(self.size.height <= 24 or self._connections_quiet, "hidden")
        if self.compact_layout:
            self.status("Saving…" if self.dirty else ("Saved" if self.current.original else "Ready"))

    def select_related_note(self, mode: str) -> None:
        self.capture_current_buffer()
        if mode == "backlinks":
            self.action_backlinks()
            return
        if mode == "follow":
            self.action_follow()
            return
        notes = [note for note in self.vault.search(workspace=self.workspace) if note.id != self.current.id]
        if not notes:
            self.notify("No notes to link yet. Capture another thought first.")
            return

        def picked(note_id: str | None) -> None:
            if not note_id:
                return
            note = next(note for note in notes if note.id == note_id)
            self.editor().insert(wiki_link(note))
            self.editor().focus()

        self.push_screen(Palette(self.note_choices(notes), "Choose a note"), picked)

    def action_backlinks(self) -> None:
        self.capture_current_buffer()
        incoming = self.current_incoming()
        outgoing = self.current_outgoing()
        if self.current.locked:
            self.notify("Encrypted note (locked). Unlock to see its outgoing links.")
        choices = self.connection_choices(incoming, outgoing)
        # Scanned here, when the panel is asked for, and not on every keystroke
        # like the counts in the bar: it reads every note in the workspace.
        if mentions := self.current_mentions():
            count = len(mentions)
            choices.append(("mentions", f"~ {count} note{'' if count == 1 else 's'} mention"
                                        f"{'s' if count == 1 else ''} this title without a link · Enter to review"))
        if not choices:
            self.notify("No links yet. Type [[ to connect this note, or insert a note link.")
            return

        def picked(key: str | None) -> None:
            if not key:
                return
            if key == "mentions":
                self.show_mentions()
            elif key.startswith("create:"):
                self.create_from_link(key.removeprefix("create:"))
            elif key.startswith("open:"):
                self.load_id(key.removeprefix("open:"))
            elif key.startswith("follow:"):
                self.follow_wiki_target(key.removeprefix("follow:"))

        self.push_screen(Palette(choices, "Connections"), picked)

    def current_mentions(self) -> list[Mention]:
        if self.current.locked or self.current.original is None:
            return []
        return unlinked_mentions(self.current, self.cached_workspace_notes(refresh=True))

    def show_mentions(self) -> None:
        """Notes that write this note's title out without linking it. Enter links the one chosen."""
        if not self.save_current():
            return
        if self.current.original is None:
            self.notify("Write something first. A note needs a title before other notes can mention it.")
            return
        if self.current.locked:
            self.notify("Encrypted note (locked). Unlock it to look for mentions of its title.")
            return
        title = self.current.title
        if len(title) < MENTION_MIN_LENGTH or title == "Untitled":
            self.notify(f"“{title}” is too short a title to look for. Mentions need at least "
                        f"{MENTION_MIN_LENGTH} characters.")
            return
        mentions = self.current_mentions()
        if not mentions:
            self.notify(f"No other note mentions “{title}” without linking it.")
            return
        notes = {note.id: note for note in self.cached_workspace_notes()}
        choices = [(mention.note_id, f"{mention.title} · line {mention.line} · {mention.snippet}")
                   for mention in mentions]
        by_note = {mention.note_id: mention for mention in mentions}
        self.push_screen(
            Palette(choices, f"Unlinked mentions of “{title}” · {len(mentions)}",
                    help="Type to filter · Enter turns that mention into a link · Esc cancel"),
            lambda key: self.link_mention_in_note(by_note[key], notes[key].original) if key else None)

    def link_mention_in_note(self, mention: Mention, original: str | None) -> None:
        target = self.current
        try:
            self.vault.update_body(mention.note_id, self.workspace,
                                   lambda body: link_mention(body, mention, target.id),
                                   expected_original=original)
        except (ConflictError, FileNotFoundError):
            self.vault.invalidate_cache()
            self.notify("That note changed on disk. Nothing was linked.", severity="warning", timeout=10)
        except (OSError, ValueError) as error:
            self.notify(failed(f"“{mention.title}” was not changed", error, "Open it and add the link there."),
                        severity="error", timeout=12)
        else:
            self.notify(f"Linked “{mention.text}” in “{mention.title}”. Its history keeps the version before.")
        self.refresh_notes()
        self.connections(refresh=True)
        if self.current_mentions():
            self.show_mentions()

    def action_follow(self) -> None:
        self.capture_current_buffer()
        editor = self.editor()
        row, column = editor.cursor_location
        if link := wiki_link_at(editor.text, row, column):
            self.follow_wiki_target(link.target)
            return
        outgoing = self.current_outgoing()
        resolved = [item for item in outgoing if item.status != "broken"]
        broken = [item for item in outgoing if item.status == "broken"]
        if len(resolved) == 1 and resolved[0].note_id:
            self.follow_wiki_target(resolved[0].target)
            return
        if resolved:
            choices = [(self.connection_target(item), item.title + (
                " · #" + item.target.split('#', 1)[1] if '#' in item.target else "")) for item in resolved]
            self.push_screen(Palette(choices, "Follow a link"),
                             lambda key: self.follow_wiki_target(key) if key else None)
            return
        if broken:
            self.follow_wiki_target(broken[0].target)
            return
        self.notify("No link under the cursor. Place the cursor on [[…]] or insert a note link.")

    def follow_wiki_target(self, target: str) -> None:
        # An exact note title wins over fragment syntax (notably titles like C#).
        exact = self.cached_link_targets().get(target, [])
        if not exact and '#' in target and '#^' not in target:
            note_target, fragment = target.split('#', 1)
            matches = (self.cached_link_targets().get(note_target, []) if note_target else [self.current])
            if len(matches) == 1:
                self.open_heading_target(matches[0].id, fragment)
            elif matches:
                self.push_screen(Palette(self.note_choices(matches),
                                         f"“{note_target}” matches {len(matches)} notes"),
                                 lambda key: self.open_heading_target(key, fragment) if key else None)
            else:
                self.notify(f'No note named {note_target}. Check the heading link text.', severity='warning')
            return
        if not exact and '#^' in target:
            from .outliner import ANCHOR, Outline
            from .outliner_ui import OutlinerScreen
            note_target, anchor = target.split('#^', 1)
            matches = self.cached_link_targets().get(note_target, []) if note_target else [self.current]
            if len(matches) != 1:
                self.notify(f'This block reference points at “{note_target}”, which ' + (
                    f'matches {len(matches)} notes. Copy permanent block reference in the outliner gives a link '
                    'by note ID.' if matches else 'is not a note in this workspace. Check the link text.'),
                    severity='warning')
                return
            if not self.save_current(explicit=True):
                return
            self.load_id(matches[0].id)
            if self.current.id != matches[0].id:
                return
            if isinstance(self.screen, OutlinerScreen):
                self.screen.update_save_status()
                outline = self.screen.outline
            else:
                outline = Outline(self.editor().text)
            blocks = [block for block in outline.walk()
                      if (match := ANCHOR.search(block.content)) and match[1] == anchor]
            if len(blocks) != 1:
                self.notify('Referenced block is missing or its anchor is duplicated.', severity='warning')
                return
            block = blocks[0]
            if isinstance(self.screen, OutlinerScreen):
                self.screen.current, self.screen.zoomed = block, block.parent
                parent = block.parent
                while parent:
                    parent.collapsed = False
                    parent = parent.parent
                self.screen.record_location()
                self.screen.rebuild()
            else:
                self.editor().move_cursor((outline.row(block), 0))
            return
        matches = self.cached_link_targets().get(target, [])
        if len(matches) == 1:
            self.load_id(matches[0].id)
            return
        if len(matches) > 1:
            self.push_screen(Palette(self.note_choices(matches), f"“{target}” matches {len(matches)} notes"),
                             lambda key: self.load_id(key) if key else None)
            return
        self.notify(f"No note named {target}. Create it, or pick another link.")
        self.push_screen(Palette([("create:" + target, f"Create note “{target}”")], "Broken link"),
                         lambda key: self.create_from_link(target) if key else None)

    def open_heading_target(self, note_id: str, fragment: str) -> None:
        """Open a heading only after the current draft is safely saved."""
        if not self.save_current(explicit=True):
            return
        try:
            note = self.vault.read(note_id, workspace=self.workspace) if note_id != self.current.id else self.current
        except (OSError, ValueError) as error:
            self.notify(failed('Could not open that heading', error), severity='error')
            return
        if note.locked:
            self.prompt_unlock(then=lambda: self.open_heading_target(note_id, fragment))
            return
        heading = resolve_heading(note.body, fragment)
        if heading is None:
            self.notify(f'Heading “{fragment}” was not found in “{note.title}”.', severity='warning')
            return
        if self.current.id != note_id:
            try:
                self.load(note)
            except (OSError, ValueError) as error:
                self.notify(failed('Could not open that heading', error), severity='error')
                return
        if self.current.id != note_id:
            return
        self.jump_to_heading_row(heading.row)

    def jump_to_heading_row(self, row: int) -> None:
        """Move in Markdown, or select the corresponding visible outline block."""
        from .outliner_ui import OutlinerScreen
        if isinstance(self.screen, OutlinerScreen):
            if not self.screen.flush():
                return
            self.screen.update_save_status()
            outline = self.screen.outline
            if outline.roots:
                block = outline.at_row(row)
                self.screen.current, self.screen.zoomed = block, block.parent
                parent = block.parent
                while parent:
                    parent.collapsed = False
                    parent = parent.parent
                self.screen.record_location()
                self.screen.rebuild()
                return
        self.editor().move_cursor((row, 0), center=True)
        self.editor().focus()

    def create_from_link(self, target: str) -> None:
        title = " ".join(target.strip().split())
        if not title:
            self.notify("That link has no title to create.")
            return
        if not self.save_current():
            return
        note = self.new_note(f"# {title}\n")
        try:
            self.vault.save(note)
        except (OSError, ValueError) as error:
            self.notify(failed(f"Could not create “{title}”", error, "The link is unchanged."), severity="error")
            return
        rewritten = stabilize_wiki_target(self.editor().text, target, note)
        if rewritten != self.editor().text:
            self.editor().load_text(rewritten)
            self.current.body = self.editor().text
            self._editor_baseline = self.editor().text
            self.dirty = True
            if not self.save_current():
                self.notify("Created the note, but could not update the [[link]] to its stable ID.",
                            severity="warning")
        self.connections(refresh=True)
        self.load(note)
        self.refresh_notes()
        self.notify(f"Created “{note.title}” from the broken link.")

    def connection_choices(self, incoming: list[LinkRef], outgoing: list[LinkRef]) -> list[tuple[str, str]]:
        choices = []
        seen: set[str] = set()
        for item in incoming:
            key = "open:" + (item.note_id or item.target)
            if key in seen:
                continue
            seen.add(key)
            snippet = f" · {item.snippet}" if item.snippet else ""
            choices.append((key, f"← {item.title or item.target}{snippet}"))
        for item in outgoing:
            if item.status == "broken":
                key = ("follow:" if '#' in item.target else "create:") + item.target
                if key in seen:
                    continue
                seen.add(key)
                snippet = f" · {item.snippet}" if item.snippet else ""
                choices.append((key, f"! {item.target} — no matching note{snippet}"))
                continue
            if item.status not in {"ok", "ambiguous"}:
                raise ValueError(f"unknown link status: {item.status}")
            key = "follow:" + self.connection_target(item)
            if key in seen:
                continue
            seen.add(key)
            snippet = f" · {item.snippet}" if item.snippet else ""
            choices.append((key, f"{connection_mark(item.status)} {item.title or item.target}{snippet}"))
        return choices

    def connection_target(self, item: LinkRef) -> str:
        """Keep heading/block destinations when selecting a connection."""
        if '#' in item.target and not self.cached_link_targets().get(item.target):
            return (item.note_id or item.target.split('#', 1)[0]) + '#' + item.target.split('#', 1)[1]
        return item.note_id or item.target
