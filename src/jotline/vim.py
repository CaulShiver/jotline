"""Vim-style keys for the note editor. Off unless the setting is on.

What is here: normal, insert and visual modes; motions, operators and counts;
text objects; one register; repeat with ``.``; search with ``/``; and undo in
which each command, or each stay in insert mode, is one step.

What is not: named registers, marks, macros and the ``:`` command line. ``:``
opens Jotline's own command list instead. Keys that are not text (Ctrl
combinations, arrows, function keys) are never taken, so every Jotline hotkey
works in every mode. That is also why redo is ``U`` and not Ctrl+R.

The functions at the top work on a list of lines and know nothing about the
editor, so the motions can be tested as plain data.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

Location = tuple[int, int]

NORMAL, INSERT, VISUAL, VISUAL_LINE = "NORMAL", "INSERT", "VISUAL", "V-LINE"
WORD = re.compile(r"\w+|[^\w\s]+")
BIG_WORD = re.compile(r"\S+")
WORD_PARTS = re.compile(r"\w+|[^\w\s]+|\s+")
BIG_WORD_PARTS = re.compile(r"\S+|\s+")
PAIRS = {"(": ")", "[": "]", "{": "}", "<": ">"}
OPENERS = {close: opener for opener, close in PAIRS.items()}
OBJECT_BRACKETS = {"(": "(", ")": "(", "b": "(", "[": "[", "]": "[", "{": "{", "}": "{", "B": "{", "<": "<",
                   ">": "<"}
QUOTES = "\"'`"
OPERATORS = "dcy><"
MAX_COUNT = 100_000
BRACKET_SCAN_ROWS = 20_000
SPECIAL_KEYS = {"escape": "escape", "enter": "enter", "backspace": "backspace", "delete": "delete"}


def first_nonblank(line: str) -> int:
    stripped = line.lstrip(" \t")
    return len(line) - len(stripped) if stripped else 0


def _spans(line: str, big: bool) -> list[tuple[int, int]]:
    return [match.span() for match in (BIG_WORD if big else WORD).finditer(line)]


def word_forward(lines: list[str], row: int, column: int, big: bool = False) -> Location:
    """Start of the next word. An empty line counts as a word, as in Vim."""
    for start, _ in _spans(lines[row], big):
        if start > column:
            return row, start
    for below in range(row + 1, len(lines)):
        if not lines[below]:
            return below, 0
        if spans := _spans(lines[below], big):
            return below, spans[0][0]
    return len(lines) - 1, len(lines[-1])


def word_back(lines: list[str], row: int, column: int, big: bool = False) -> Location:
    for start, _ in reversed(_spans(lines[row], big)):
        if start < column:
            return row, start
    for above in range(row - 1, -1, -1):
        if not lines[above]:
            return above, 0
        if spans := _spans(lines[above], big):
            return above, spans[-1][0]
    return 0, 0


def word_end(lines: list[str], row: int, column: int, big: bool = False) -> Location:
    """Last character of this word, or of the next one when already there."""
    for _, end in _spans(lines[row], big):
        if end - 1 > column:
            return row, end - 1
    for below in range(row + 1, len(lines)):
        if spans := _spans(lines[below], big):
            return below, spans[0][1] - 1
    return len(lines) - 1, max(0, len(lines[-1]) - 1)


def paragraph_edge(lines: list[str], row: int, forward: bool) -> Location:
    """The next blank line in that direction, or the end of the text."""
    step = 1 if forward else -1
    last = len(lines) - 1
    while 0 <= row + step <= last and not lines[row].strip():
        row += step
    while 0 <= row + step <= last:
        row += step
        if not lines[row].strip():
            return row, 0
    return (last, len(lines[last])) if forward else (0, 0)


def find_character(line: str, column: int, character: str, *, forward: bool, till: bool,
                   count: int = 1, repeated: bool = False) -> int | None:
    """Column for f, F, t and T, or None when the character is not there that many times."""
    position = column
    if till and repeated:
        # Repeating t would otherwise find the character it already stopped in front of.
        position += 1 if forward else -1
    for _ in range(count):
        position = line.find(character, position + 1) if forward else line.rfind(character, 0, max(position, 0))
        if position < 0:
            return None
    if till:
        position += -1 if forward else 1
    return position


def matching_bracket(lines: list[str], row: int, column: int) -> Location | None:
    """Where % goes: the partner of the first bracket at or after the cursor on this line."""
    line = lines[row]
    start = next((index for index in range(column, len(line)) if line[index] in "()[]{}"), None)
    if start is None:
        return None
    here = line[start]
    partner, step = (PAIRS[here], 1) if here in PAIRS else (OPENERS[here], -1)
    depth, current, position = 0, row, start
    for _ in range(BRACKET_SCAN_ROWS):
        text = lines[current]
        while 0 <= position < len(text):
            if text[position] == here:
                depth += 1
            elif text[position] == partner:
                depth -= 1
                if depth == 0:
                    return current, position
            position += step
        current += step
        if not 0 <= current < len(lines):
            return None
        position = 0 if step > 0 else len(lines[current]) - 1
    return None


def word_object(lines: list[str], row: int, column: int, *, around: bool, big: bool = False
                ) -> tuple[Location, Location]:
    """iw and aw: the word, run of punctuation or run of spaces under the cursor, as [start, end)."""
    line = lines[row]
    if not line:
        return (row, 0), (row, 0)
    column = min(column, len(line) - 1)
    spans = [match.span() for match in (BIG_WORD_PARTS if big else WORD_PARTS).finditer(line)]
    index = next(position for position, (start, end) in enumerate(spans) if start <= column < end)
    start, end = spans[index]
    if around:
        def blank(position: int) -> bool:
            return 0 <= position < len(spans) and line[spans[position][0]].isspace()

        if line[start].isspace():
            if index + 1 < len(spans):
                end = spans[index + 1][1]
        elif blank(index + 1):
            end = spans[index + 1][1]
        elif blank(index - 1):
            start = spans[index - 1][0]
    return (row, start), (row, end)


def quote_object(lines: list[str], row: int, column: int, quote: str, *, around: bool
                 ) -> tuple[Location, Location] | None:
    """i" and a": the quoted text the cursor is in, or the next one on the line."""
    line = lines[row]
    marks = [index for index, character in enumerate(line)
             if character == quote and (index == 0 or line[index - 1] != "\\")]
    pairs = list(zip(marks[::2], marks[1::2], strict=False))
    chosen = (next((pair for pair in pairs if pair[0] <= column <= pair[1]), None)
              or next((pair for pair in pairs if pair[0] > column), None))
    if chosen is None:
        return None
    start, end = chosen
    if not around:
        return (row, start + 1), (row, end)
    after = end + 1
    while after < len(line) and line[after] in " \t":
        after += 1
    if after > end + 1:
        return (row, start), (row, after)
    while start > 0 and line[start - 1] in " \t":
        start -= 1
    return (row, start), (row, end + 1)


def bracket_object(lines: list[str], row: int, column: int, opener: str, *, around: bool
                   ) -> tuple[Location, Location] | None:
    """i( and a(: the bracket pair around the cursor, or the next one that opens on this line."""
    close = PAIRS[opener]
    found = None
    depth, current, position = 0, row, min(column, max(len(lines[row]) - 1, 0))
    origin = (current, position)
    for _ in range(BRACKET_SCAN_ROWS):
        text = lines[current]
        while 0 <= position < len(text):
            character = text[position]
            if character == close and (current, position) != origin:
                depth += 1
            elif character == opener:
                if depth == 0:
                    found = (current, position)
                    break
                depth -= 1
            position -= 1
        if found is not None or current == 0:
            break
        current -= 1
        position = len(lines[current]) - 1
    if found is None:
        ahead = lines[row].find(opener, column)
        if ahead < 0:
            return None
        found = (row, ahead)
    partner = matching_bracket(lines, *found)
    if partner is None:
        return None
    if around:
        return found, (partner[0], partner[1] + 1)
    return (found[0], found[1] + 1), partner


def paragraph_rows(lines: list[str], row: int, *, around: bool) -> tuple[int, int]:
    """ip and ap: the rows of the paragraph (or run of blank lines) under the cursor."""
    blank = not lines[row].strip()
    first = last = row
    while first > 0 and (not lines[first - 1].strip()) == blank:
        first -= 1
    while last < len(lines) - 1 and (not lines[last + 1].strip()) == blank:
        last += 1
    if around:
        extended = last
        while extended < len(lines) - 1 and (not lines[extended + 1].strip()) != blank:
            extended += 1
        if extended > last:
            last = extended
        else:
            while first > 0 and (not lines[first - 1].strip()) != blank:
                first -= 1
    return first, last


def join_lines(lines: list[str]) -> tuple[str, int]:
    """J: the lines as one, and the column where the last join happened."""
    joined, seam = lines[0], len(lines[0])
    for line in lines[1:]:
        tail = line.lstrip(" \t")
        joined = joined.rstrip(" \t") if tail else joined
        seam = len(joined)
        if tail and joined and not tail.startswith(")"):
            joined += " "
        joined += tail
    return joined, seam


@dataclass(frozen=True)
class Motion:
    target: Location
    linewise: bool = False
    inclusive: bool = False


@dataclass(frozen=True)
class Span:
    """What an operator works on: characters in [start, end), or whole rows."""
    start: Location
    end: Location
    linewise: bool = False


class Vim:
    """The key state for one editor. ``handle`` says whether it took the key."""

    def __init__(self, editor) -> None:
        self.editor = editor
        self.register: tuple[str, bool] = ("", False)
        self.last_find: tuple[str, bool, bool] | None = None
        self.last_search = ""
        self.last_change: tuple[list[str], str | None] | None = None
        self.reset()

    # State ---------------------------------------------------------------------------------------

    def reset(self) -> None:
        """A note was loaded. Text opens in normal mode; an empty note is ready to type in."""
        self.mode = NORMAL if self.editor.text else INSERT
        self.anchor: Location | None = None
        self.goal: int | None = None
        self.keys: list[str] = []
        self.replaying = False
        self._changes = 0
        self._marker = None
        self._insert_origin: tuple[str, int, int] | None = None
        self._insert_keys: list[str] | None = None
        self._selection = None
        self._cursor: Location | None = None
        self.clear()

    def clear(self) -> None:
        self.count = ""
        self.operator = ""
        self.operator_count = ""
        self.prefix = ""
        self.keys = []

    @property
    def label(self) -> str:
        """For the status line: the mode and any command still being typed."""
        typed = self.operator_count + self.operator + self.count + self.prefix
        return f"{self.mode} {typed}" if typed and self.mode != INSERT else self.mode

    def changed(self) -> None:
        notify = getattr(self.editor.app, "vim_changed", None)
        if notify is not None:
            notify()

    @property
    def lines(self) -> list[str]:
        return self.editor.document.lines

    @property
    def cursor(self) -> Location:
        if self.mode in (VISUAL, VISUAL_LINE) and self._cursor is not None:
            return self._cursor
        return self.editor.cursor_location

    def total(self) -> int:
        return min(MAX_COUNT, int(self.operator_count or 1) * int(self.count or 1))

    # Keys ----------------------------------------------------------------------------------------

    def handle(self, event) -> bool:
        if event.is_printable and event.character:
            token = event.character
        else:
            token = SPECIAL_KEYS.get(event.key, "")
        if not token:
            return False
        if self.mode == INSERT:
            if token != "escape":
                return False
            self.leave_insert()
            self.changed()
            return True
        self.press(token)
        self.changed()
        return True

    def press(self, token: str) -> None:
        """One key in normal or visual mode."""
        self.adopt_selection()
        self.keys.append(token)
        if token == "escape":
            self.to_normal()
            self.clear()
            return
        if self.prefix:
            prefix, self.prefix = self.prefix, ""
            self.prefixed(prefix, token)
            return
        if token.isdigit() and (token != "0" or self.count):
            self.count = (self.count + token)[:7]
            return
        visual = self.mode in (VISUAL, VISUAL_LINE)
        if token in OPERATORS:
            if visual:
                self.operate(token, self.visual_span())
            elif self.operator == token:
                row = self.cursor[0]
                last = min(len(self.lines) - 1, row + self.total() - 1)
                self.operate(token, Span((row, 0), (last, 0), True))
            elif self.operator:
                self.clear()
            else:
                self.operator, self.operator_count, self.count = token, self.count, ""
            return
        if token in "gfFtTrz" and not (token == "r" and self.operator):
            self.prefix = token
            return
        if token in "ia" and (self.operator or visual):
            self.prefix = token
            return
        motion = self.motion(token)
        if motion is not None:
            self.moved(motion, vertical=token in "jk")
            return
        if self.operator:
            self.clear()
            return
        if visual:
            self.visual_command(token)
        else:
            self.command(token)

    def prefixed(self, prefix: str, token: str) -> None:
        if prefix in "fFtT":
            self.last_find = (token, prefix in "ft", prefix in "tT")
            self.moved(self.find_motion(*self.last_find))
        elif prefix == "r":
            self.replace_characters(token)
        elif prefix == "g":
            motion = None
            if token == "g":
                row = min(int(self.count or self.operator_count) - 1, len(self.lines) - 1) if (
                    self.count or self.operator_count) else 0
                motion = Motion((row, first_nonblank(self.lines[row])), linewise=True)
            elif token in "jk" and not self.operator:
                # Screen lines, for long wrapped paragraphs. j and k move by lines of the file.
                for _ in range(self.total()):
                    target = (self.editor.get_cursor_down_location() if token == "j"
                              else self.editor.get_cursor_up_location())
                    self.place(target)
                self.clear()
                return
            self.moved(motion)
        elif prefix == "z":
            if token == "z":
                self.editor.scroll_cursor_visible(center=True)
            self.clear()
        elif prefix in "ia":
            self.text_object(token, around=prefix == "a")

    # Motions -------------------------------------------------------------------------------------

    def motion(self, token: str) -> Motion | None:
        lines, (row, column), count = self.lines, self.cursor, self.total()
        counted = bool(self.count or self.operator_count)
        last = len(lines) - 1
        line = lines[row]
        if token in ("h", "backspace"):
            return Motion((row, max(0, column - count)))
        if token in ("l", " "):
            return Motion((row, min(len(line), column + count)))
        if token in "jk":
            target = max(0, min(last, row + (count if token == "j" else -count)))
            if target == row:
                # Already on the first or last line: nothing to move over, and nothing for d or y to take.
                return None if self.operator else Motion((row, column))
            goal = self.goal if self.goal is not None else column
            return Motion((target, min(goal, len(lines[target]))), linewise=True)
        if token in ("enter", "+", "-", "_"):
            offset = count - 1 if token == "_" else (-count if token == "-" else count)
            target = max(0, min(last, row + offset))
            return Motion((target, first_nonblank(lines[target])), linewise=True)
        if token in "wW":
            position, previous = (row, column), (row, column)
            if self.operator == "c" and column < len(line) and not line[column].isspace():
                # cw changes to the end of the word and leaves the space after it, as Vim does.
                position = (row, next(end for start, end in _spans(line, token == "W") if start <= column < end) - 1)
                for _ in range(count - 1):
                    position = word_end(lines, *position, token == "W")
                return Motion(position, inclusive=True)
            for _ in range(count):
                previous, position = position, word_forward(lines, *position, token == "W")
            if self.operator and position[0] > previous[0]:
                # dw on the last word of a line stops at the end of that line.
                position = (previous[0], len(lines[previous[0]]))
            return Motion(position)
        if token in "bB":
            position = (row, column)
            for _ in range(count):
                position = word_back(lines, *position, token == "B")
            return Motion(position)
        if token in "eE":
            position = (row, column)
            for _ in range(count):
                position = word_end(lines, *position, token == "E")
            return Motion(position, inclusive=True)
        if token == "0":
            return Motion((row, 0))
        if token == "^":
            return Motion((row, first_nonblank(line)))
        if token == "|":
            return Motion((row, min(len(line), count - 1)))
        if token == "$":
            target = min(last, row + count - 1)
            return Motion((target, max(0, len(lines[target]) - 1)), inclusive=bool(lines[target]))
        if token == "G":
            target = min(count - 1, last) if counted else last
            return Motion((target, first_nonblank(lines[target])), linewise=True)
        if token in "{}":
            position = (row, column)
            for _ in range(count):
                position = paragraph_edge(lines, position[0], token == "}")
            return Motion(position)
        if token == "%":
            target = matching_bracket(lines, row, column)
            return Motion(target, inclusive=True) if target else Motion((row, column))
        if token in ";," and self.last_find:
            character, forward, till = self.last_find
            return self.find_motion(character, forward if token == ";" else not forward, till, repeated=True)
        return None

    def find_motion(self, character: str, forward: bool, till: bool, repeated: bool = False) -> Motion | None:
        row, column = self.cursor
        found = find_character(self.lines[row], column, character, forward=forward, till=till,
                               count=self.total(), repeated=repeated)
        if found is None:
            return None
        return Motion((row, found), inclusive=forward)

    def moved(self, motion: Motion | None, *, vertical: bool = False) -> None:
        """Finish a motion: move there, or hand the text it crosses to the waiting operator."""
        if motion is None:
            self.clear()
            return
        if self.operator:
            start, end = sorted((self.cursor, motion.target))
            if motion.linewise:
                span = Span((start[0], 0), (end[0], 0), True)
            else:
                if motion.inclusive:
                    end = (end[0], min(len(self.lines[end[0]]), end[1] + 1))
                span = Span(start, end)
            self.operate(self.operator, span)
            return
        if vertical:
            if self.goal is None:
                self.goal = self.cursor[1]
        else:
            self.goal = None
        self.place(motion.target)
        self.clear()

    def clamp(self, location: Location) -> Location:
        row = max(0, min(len(self.lines) - 1, location[0]))
        limit = len(self.lines[row]) if self.mode == INSERT else max(0, len(self.lines[row]) - 1)
        return row, max(0, min(limit, location[1]))

    def place(self, location: Location) -> None:
        """Put the cursor there; in a visual mode the selection follows it."""
        location = self.clamp(location)
        if self.mode in (VISUAL, VISUAL_LINE):
            self._cursor = location
            self.show_selection()
        else:
            self.editor.move_cursor(location)

    # Visual modes --------------------------------------------------------------------------------

    def adopt_selection(self) -> None:
        """Keep in step with what the mouse or Shift+arrows did to the selection."""
        selection = self.editor.selection
        if self.mode in (VISUAL, VISUAL_LINE):
            if selection != self._selection:
                self.mode, self.anchor, self._cursor = NORMAL, None, None
        if self.mode == NORMAL and not selection.is_empty:
            start, end = selection.start, selection.end
            if end > start:
                end = (end[0], end[1] - 1) if end[1] else (end[0] - 1, len(self.lines[end[0] - 1]))
            else:
                start = (start[0], start[1] - 1) if start[1] else start
            self.mode, self.anchor, self._cursor = VISUAL, self.clamp(start), self.clamp(end)
            self.show_selection()

    def show_selection(self) -> None:
        from textual.widgets.text_area import Selection

        anchor, cursor = self.anchor, self._cursor
        if self.mode == VISUAL_LINE:
            first, last = sorted((anchor[0], cursor[0]))
            start, end = (first, 0), (last, len(self.lines[last]))
            selection = Selection(start, end) if cursor[0] >= anchor[0] else Selection(end, start)
        elif cursor >= anchor:
            selection = Selection(anchor, cursor)
        else:
            selection = Selection((anchor[0], min(len(self.lines[anchor[0]]), anchor[1] + 1)), cursor)
        self.editor.selection = selection
        self._selection = self.editor.selection
        self.editor.scroll_cursor_visible()

    def visual_span(self) -> Span:
        start, end = sorted((self.anchor, self._cursor))
        if self.mode == VISUAL_LINE:
            return Span((start[0], 0), (end[0], 0), True)
        return Span(start, (end[0], min(len(self.lines[end[0]]), end[1] + 1)))

    def to_normal(self, location: Location | None = None) -> None:
        if self.mode in (VISUAL, VISUAL_LINE):
            location = self._cursor if location is None else location
        self.mode, self.anchor, self._cursor = NORMAL, None, None
        self.editor.move_cursor(self.clamp(self.editor.cursor_location if location is None else location))

    def start_visual(self, mode: str) -> None:
        if self.mode == mode:
            self.to_normal()
        else:
            if self.mode == NORMAL:
                self.anchor = self._cursor = self.clamp(self.editor.cursor_location)
            self.mode = mode
            self.show_selection()
        self.clear()

    def visual_command(self, token: str) -> None:
        if token in "vV":
            self.start_visual(VISUAL if token == "v" else VISUAL_LINE)
        elif token == "o":
            self.anchor, self._cursor = self._cursor, self.anchor
            self.show_selection()
            self.clear()
        elif token in ("x", "delete", "X", "D"):
            self.operate("d", self.visual_span() if token in ("x", "delete") else self.rows_of(self.visual_span()))
        elif token in "sSC":
            self.operate("c", self.visual_span() if token == "s" else self.rows_of(self.visual_span()))
        elif token == "Y":
            self.operate("y", self.rows_of(self.visual_span()))
        elif token == "J":
            span = self.visual_span()
            self.join(span.start[0], max(span.end[0], span.start[0] + 1))
        elif token == "~":
            self.swap_case(self.visual_span())
        elif token in "pP":
            self.paste_over(self.visual_span())
        elif token in "/nN*#:":
            self.command(token)
        else:
            self.clear()

    @staticmethod
    def rows_of(span: Span) -> Span:
        return Span((span.start[0], 0), (span.end[0], 0), True)

    # Text objects --------------------------------------------------------------------------------

    def text_object(self, token: str, *, around: bool) -> None:
        lines, (row, column) = self.lines, self.cursor
        span = None
        if token in "wW":
            span = Span(*word_object(lines, row, column, around=around, big=token == "W"))
        elif token in QUOTES:
            if found := quote_object(lines, row, column, token, around=around):
                span = Span(*found)
        elif token in OBJECT_BRACKETS:
            if found := bracket_object(lines, row, column, OBJECT_BRACKETS[token], around=around):
                span = Span(*found)
        elif token == "p":
            first, last = paragraph_rows(lines, row, around=around)
            span = Span((first, 0), (last, 0), True)
        if span is None:
            self.clear()
        elif self.operator:
            self.operate(self.operator, span)
        else:
            self.mode = VISUAL_LINE if span.linewise else VISUAL
            self.anchor = span.start
            self._cursor = (span.end if span.linewise
                            else (span.end[0], max(span.start[1], span.end[1] - 1)) if span.end > span.start
                            else span.start)
            self.show_selection()
            self.clear()

    # Operators -----------------------------------------------------------------------------------

    def text_of(self, span: Span) -> str:
        if span.linewise:
            return "\n".join(self.lines[span.start[0]:span.end[0] + 1])
        return self.editor.get_text_range(span.start, span.end).replace(self.editor.document.newline, "\n")

    def editable(self) -> bool:
        return not self.editor.read_only

    def operate(self, operator: str, span: Span) -> None:
        # A change made to a visual selection is not repeated by "." here; the last normal-mode change stays.
        keys = [] if self.mode in (VISUAL, VISUAL_LINE) else list(self.keys)
        if operator == "y":
            self.register = (self.text_of(span), span.linewise)
            copy = getattr(self.editor.app, "copy_to_clipboard", None)
            if copy is not None and self.register[0]:
                copy(self.register[0])
            self.to_normal(min(span.start, self.cursor) if not span.linewise
                           else (span.start[0], self.cursor[1]) if span.start[0] < self.cursor[0] else self.cursor)
            self.clear()
            return
        if not self.editable():
            self.to_normal()
            self.clear()
            return
        self.begin_change()
        if operator == "d":
            self.register = (self.text_of(span), span.linewise)
            self.to_normal(self.delete(span))
        elif operator == "c":
            self.register = (self.text_of(span), span.linewise)
            if span.linewise:
                first, last = span.start[0], span.end[0]
                indent = self.lines[first][:first_nonblank(self.lines[first])]
                self.editor.replace(indent, (first, 0), (last, len(self.lines[last])))
                location = (first, len(indent))
            else:
                self.editor.replace("", span.start, span.end)
                location = span.start
            self.mode, self.anchor, self._cursor = NORMAL, None, None
            self.enter_insert(location, keys)
            self.clear()
            return
        else:
            from .markdown_editor import indent_lines

            first, last = span.start[0], span.end[0]
            if last > first and not span.linewise and span.end[1] == 0:
                last -= 1
            shifted = indent_lines(self.lines[first:last + 1], outdent=operator == "<")
            self.editor.replace("\n".join(shifted), (first, 0), (last, len(self.lines[last])))
            self.to_normal((first, first_nonblank(self.lines[first])))
        self.finish_change(keys)

    def delete(self, span: Span) -> Location:
        """Remove the span and say where the cursor belongs."""
        lines = self.lines
        if not span.linewise:
            self.editor.replace("", span.start, span.end)
            return span.start
        first, last = span.start[0], span.end[0]
        if last < len(lines) - 1:
            self.editor.replace("", (first, 0), (last + 1, 0))
        elif first > 0:
            self.editor.replace("", (first - 1, len(lines[first - 1])), (last, len(lines[last])))
        else:
            self.editor.replace("", (0, 0), (last, len(lines[last])))
        row = min(first, len(self.lines) - 1)
        return row, first_nonblank(self.lines[row])

    # Commands ------------------------------------------------------------------------------------

    def command(self, token: str) -> None:
        """A normal-mode key that is not a motion or an operator."""
        row, column = self.cursor
        line = self.lines[row]
        count = self.total()
        keys = list(self.keys)
        aliases = {"x": ("d", "l"), "delete": ("d", "l"), "X": ("d", "h"), "D": ("d", "$"), "C": ("c", "$"),
                   "s": ("c", "l"), "S": ("c", "c"), "Y": ("y", "y")}
        if token in aliases:
            operator, target = aliases[token]
            if token in ("x", "delete", "s") and not line:
                if token == "s" and self.editable():
                    self.begin_change()
                    self.enter_insert((row, 0), keys)
                self.clear()
                return
            self.operator, self.operator_count, self.count = operator, self.count, ""
            self.keys = keys
            if target in OPERATORS:
                last = min(len(self.lines) - 1, row + count - 1)
                self.operate(operator, Span((row, 0), (last, 0), True))
            else:
                self.moved(self.motion(target))
            return
        if token in "vV":
            self.start_visual(VISUAL if token == "v" else VISUAL_LINE)
            return
        if token == ":":
            self.clear()
            self.editor.app.action_commands()
            return
        if token == "/":
            self.clear()
            self.ask_search()
            return
        if token in "nN*#":
            if token in "*#":
                start, end = word_object(self.lines, row, column, around=False)
                word = line[start[1]:end[1]]
                if word.strip():
                    self.last_search = word
            self.search(forward=token in "n*", count=count)
            self.clear()
            return
        if token == "u" or token == "U":
            for _ in range(count):
                (self.editor.action_undo if token == "u" else self.editor.action_redo)()
            self.editor.move_cursor(self.clamp(self.editor.cursor_location))
            self.clear()
            return
        if not self.editable():
            self.clear()
            return
        if token == ".":
            self.repeat(count)
        elif token in "iaIAoO":
            self.begin_change()
            if token in "oO":
                indent = line[:first_nonblank(line)]
                if token == "o":
                    self.editor.replace("\n" + indent, (row, len(line)), (row, len(line)))
                    location = (row + 1, len(indent))
                else:
                    self.editor.replace(indent + "\n", (row, 0), (row, 0))
                    location = (row, len(indent))
            else:
                location = {"i": (row, column), "a": (row, min(len(line), column + 1)),
                            "I": (row, first_nonblank(line)), "A": (row, len(line))}[token]
            self.enter_insert(location, keys)
            self.clear()
        elif token in "pP":
            self.paste(after=token == "p", count=count, keys=keys)
        elif token == "J":
            self.join(row, min(len(self.lines) - 1, row + max(count, 2) - 1), keys)
        elif token == "~":
            self.swap_case(Span((row, column), (row, min(len(line), column + count))), keys)
        else:
            self.clear()

    def replace_characters(self, character: str) -> None:
        row, column = self.cursor
        count = self.total()
        keys = list(self.keys)
        if (self.mode == NORMAL and self.editable() and len(character) == 1 and character.isprintable()
                and column + count <= len(self.lines[row])):
            self.begin_change()
            self.editor.replace(character * count, (row, column), (row, column + count))
            self.editor.move_cursor((row, column + count - 1))
            self.finish_change(keys)
        else:
            self.clear()

    def swap_case(self, span: Span, keys: list[str] | None = None) -> None:
        if not self.editable():
            self.to_normal()
            self.clear()
            return
        visual = self.mode != NORMAL
        if span.linewise:
            span = Span(span.start, (span.end[0], len(self.lines[span.end[0]])))
        self.begin_change()
        self.editor.replace(self.text_of(span).swapcase(), span.start, span.end)
        self.to_normal(span.start if visual else span.end)
        self.finish_change(None if visual else keys)

    def join(self, first: int, last: int, keys: list[str] | None = None) -> None:
        last = min(last, len(self.lines) - 1)
        if last <= first or not self.editable():
            self.to_normal()
            self.clear()
            return
        visual = self.mode != NORMAL
        joined, seam = join_lines(self.lines[first:last + 1])
        self.begin_change()
        self.editor.replace(joined, (first, 0), (last, len(self.lines[last])))
        self.to_normal((first, seam))
        self.finish_change(None if visual else keys)

    def fits(self, added: str) -> bool:
        from .limits import EDIT_LIMIT_BYTES

        if len(self.editor.text.encode("utf-8")) + len(added.encode("utf-8")) <= EDIT_LIMIT_BYTES:
            return True
        self.editor.app.notify("That would take this note past its size limit, so nothing was pasted.",
                               severity="warning")
        return False

    def paste(self, *, after: bool, count: int, keys: list[str]) -> None:
        text, linewise = self.register
        if not text and not linewise or not self.fits(text * count):
            self.clear()
            return
        row, column = self.cursor
        line = self.lines[row]
        self.begin_change()
        if linewise:
            block = "\n".join([text] * count)
            if after:
                self.editor.replace("\n" + block, (row, len(line)), (row, len(line)))
                target = row + 1
            else:
                self.editor.replace(block + "\n", (row, 0), (row, 0))
                target = row
            self.editor.move_cursor((target, first_nonblank(self.lines[target])))
        else:
            at = (row, min(len(line), column + 1)) if after and line else (row, column)
            block = text * count
            self.editor.replace(block, at, at)
            if "\n" in block:
                self.editor.move_cursor(self.clamp(at))
            else:
                self.editor.move_cursor((row, at[1] + len(block) - 1))
        self.finish_change(keys)

    def paste_over(self, span: Span) -> None:
        text, linewise = self.register
        if not self.editable() or not self.fits(text):
            self.to_normal()
            self.clear()
            return
        replaced = (self.text_of(span), span.linewise)
        self.begin_change()
        if span.linewise:
            first, last = span.start[0], span.end[0]
            self.editor.replace(text, (first, 0), (last, len(self.lines[last])))
            location = (first, first_nonblank(self.lines[first]))
        else:
            block = f"\n{text}\n" if linewise else text
            self.editor.replace(block, span.start, span.end)
            location = span.start
        self.register = replaced
        self.to_normal(location)
        self.finish_change(None)

    # Insert mode, undo and repeat ----------------------------------------------------------------

    def enter_insert(self, location: Location, keys: list[str]) -> None:
        self.mode = INSERT
        self.editor.move_cursor(location)
        text = self.editor.text
        offset = self.editor.char_offset(self.editor.cursor_location, text)
        self._insert_origin = (text, offset, len(text) - offset)
        self._insert_keys = keys

    def leave_insert(self) -> None:
        typed = None
        if self._insert_origin is not None:
            before, offset, tail = self._insert_origin
            text = self.editor.text
            if len(text) - tail >= offset and text[:offset] == before[:offset] and (
                    not tail or text[-tail:] == before[-tail:]):
                typed = text[offset:len(text) - tail]
            self._insert_origin = None
        row, column = self.editor.cursor_location
        self.mode = NORMAL
        self.editor.move_cursor(self.clamp((row, column - 1 if column else 0)))
        keys, self._insert_keys = self._insert_keys, None
        self.finish_change(keys, typed)

    def _undo_stack(self):
        return getattr(self.editor.history, "_undo_stack", None)

    def begin_change(self) -> None:
        """Start one undo step. Every edit until the matching finish_change is undone together."""
        self._changes += 1
        if self._changes > 1:
            return
        self.editor.history.checkpoint()
        stack = self._undo_stack()
        self._marker = (stack[-1] if stack else None, 0 if stack is None else len(stack))

    def finish_change(self, keys: list[str] | None, typed: str | None = None) -> None:
        if keys and not self.replaying:
            self.last_change = (keys, typed)
        self.clear()
        if self._changes == 0:
            return
        self._changes -= 1
        if self._changes:
            return
        self.editor.history.checkpoint()
        stack = self._undo_stack()
        if stack is None or self._marker is None:
            return
        top, size = self._marker
        self._marker = None
        if top is None:
            fresh = list(stack) if size == 0 else []
        elif any(batch is top for batch in stack):
            fresh = []
            while stack and stack[-1] is not top:
                fresh.insert(0, stack.pop())
            for batch in fresh:
                stack.append(batch)
        else:
            fresh = []
        if len(fresh) > 1:
            for _ in fresh:
                stack.pop()
            stack.append([edit for batch in fresh for edit in batch])

    def repeat(self, count: int) -> None:
        if self.last_change is None or self.replaying:
            self.clear()
            return
        keys, typed = self.last_change
        self.replaying = True
        self.begin_change()
        try:
            for _ in range(count):
                self.clear()
                for token in keys:
                    self.press(token)
                if self.mode == INSERT:
                    if typed:
                        at = self.editor.cursor_location
                        self.editor.replace(typed, at, at)
                        self.editor.move_cursor(self.editor.location_at(
                            self.editor.char_offset(at) + len(typed.replace("\n", self.editor.document.newline))))
                    self.leave_insert()
        finally:
            self.replaying = False
            self.mode = NORMAL if self.mode == INSERT else self.mode
            self.finish_change(None)

    # Search --------------------------------------------------------------------------------------

    def ask_search(self) -> None:
        from .modal import TextPrompt

        def found(query: str | None) -> None:
            if query:
                self.last_search = query
                self.search(forward=True)
                self.changed()

        self.editor.app.push_screen(TextPrompt("Search this note", "Text to find · then n next · N previous",
                                               self.last_search), found)

    def search(self, *, forward: bool, count: int = 1) -> None:
        """Move to the next place the text appears, wrapping at the ends. Capitals make it case-sensitive."""
        query = self.last_search
        if not query:
            return
        text = self.editor.text
        haystack, needle = (text, query) if query != query.lower() else (text.lower(), query.lower())
        offset = self.editor.char_offset(self.cursor, text)
        for _ in range(count):
            if forward:
                found = haystack.find(needle, offset + 1)
                found = haystack.find(needle) if found < 0 else found
            else:
                found = haystack.rfind(needle, 0, max(0, offset + len(needle) - 1))
                found = haystack.rfind(needle) if found < 0 else found
            if found < 0:
                self.editor.app.notify(f"“{query}” is not in this note")
                return
            offset = found
        location = self.editor.location_at(offset, text)
        self.place(location)
        self.editor.scroll_cursor_visible(center=True)
