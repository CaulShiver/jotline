"""Checkbox tasks gathered across notes, with optional due dates and repeat rules."""
from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
import re
from typing import NamedTuple

TASK = re.compile(r"(?P<lead>[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+\[)(?P<mark>[ xX])(?P<gap>\][ \t]+)(?P<text>\S.*)")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
BACKTICK_RUN = re.compile(r"`+|\n")


def code_spans(line: str, start: int = 0) -> list[tuple[int, int]]:
    """Disjoint inline code ranges, matching complete equal-length backtick runs.

    Index the next run of each length once instead of retrying a backtracking
    expression at every backtick. An unmatched opener stays ordinary text;
    a matched opener consumes every intervening run. Newlines remain barriers,
    matching the editor's line-based inline syntax.
    """
    runs: list[tuple[int, int]] = []
    closers: list[int | None] = []
    previous: dict[int, int] = {}
    for match in BACKTICK_RUN.finditer(line, start):
        if match[0] == "\n":
            previous.clear()
            continue
        if match.start() and line[match.start() - 1] == "`":
            continue  # Never treat a suffix of a longer run as a delimiter.
        length = match.end() - match.start()
        index = len(runs)
        if length in previous:
            closers[previous[length]] = index
        previous[length] = index
        runs.append(match.span())
        closers.append(None)
    spans = []
    index = 0
    while index < len(runs):
        closing = closers[index]
        if closing is None:
            index += 1
        else:
            spans.append((runs[index][0], runs[closing][1]))
            index = closing + 1
    return spans


def opens_fence(line: str) -> re.Match | None:
    marker = FENCE.fullmatch(line)
    return marker if marker and not (marker[1][0] == '`' and '`' in marker[2]) else None


def closes_fence(line: str, opener: re.Match) -> bool:
    """Whether a line closes this opener under the shared fenced-code rules."""
    marker = FENCE.fullmatch(line)
    return bool(marker and marker[1][0] == opener[1][0]
                and len(marker[1]) >= len(opener[1]) and not marker[2].strip())


def fenced_rows(lines: list[str]) -> set[int]:
    """Rows inside or delimiting a fenced code block.

    The one place fence state is decided, so the editor, task gathering,
    exports and the heading outline agree on which lines are code. As in
    CommonMark, a backtick fence whose info string contains a backtick does not
    open a block, and a block closes on a fence of the same character at least
    as long as the opener with nothing after it.
    """
    rows, fence = set(), None
    for row, line in enumerate(lines):
        if fence is not None:
            rows.add(row)
            if closes_fence(line, fence):
                fence = None
        elif marker := opens_fence(line):
            fence = marker
            rows.add(row)
    return rows


def split_lines(body: str) -> list[tuple[str, str]]:
    """(content, line ending) pairs following str.splitlines, the editor's line model."""
    pairs = []
    for line in body.splitlines(keepends=True):
        content = line.splitlines()[0]
        pairs.append((content, line[len(content):]))
    return pairs


# `due:2026-09-20`, or the 📅 marker used by Obsidian's Tasks plugin.
DUE = re.compile(r"(?:(?<!\S)due:|\U0001F4C5\uFE0F?[ \t]*)(\d{4}-\d{2}-\d{2})(?!\S)")


# A recurring task that was ticked records the day, so the finished copy and
# the next one can be told apart: `done:2026-09-20`, or Obsidian's ✅ form.
DONE = re.compile(r"[ \t]*(?:(?<!\S)done:|\u2705\uFE0F?[ \t]*)\d{4}-\d{2}-\d{2}(?!\S)")

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
UNITS = {"d": "day", "day": "day", "w": "week", "week": "week", "m": "month", "month": "month",
         "y": "year", "year": "year"}
_PERIOD = r"days?|weeks?|months?|years?|weekdays?|" + "|".join(day + "s?" for day in WEEKDAYS)
# `every:week`, `every:2weeks`, `every:3d`, `every:weekday`, `every:monday`.
# `after:` counts from the day the task is ticked instead of from its due date.
EVERY = re.compile(r"(?<!\S)(every|after):(\d{1,3})?(" + _PERIOD + r"|[dwmy]|"
                   + "|".join(day[:3] for day in WEEKDAYS) + r")(?!\S)", re.IGNORECASE)
# Obsidian's Tasks plugin: `🔁 every 2 weeks`, `🔁 every weekday`, `🔁 every Sunday when done`.
EVERY_EMOJI = re.compile(r"\U0001F501\uFE0F?[ \t]*every[ \t]+(?:(\d{1,3})[ \t]+)?(" + _PERIOD + r")"
                         r"((?:[ \t]+when[ \t]+done)?)(?![\w-])", re.IGNORECASE)


@dataclass(frozen=True)
class Repeat:
    """How often a task comes back. `unit` is day, week, month, year, weekday or a day name."""
    count: int
    unit: str
    from_done: bool
    emoji: bool

    def after(self, start: date) -> date:
        """The first occurrence strictly after `start`."""
        if self.unit == "weekday":
            when = start + timedelta(days=1)
            while when.weekday() > 4:
                when += timedelta(days=1)
            return when
        if self.unit in WEEKDAYS:
            ahead = (WEEKDAYS.index(self.unit) - start.weekday() - 1) % 7 + 1
            return start + timedelta(days=ahead + 7 * (self.count - 1))
        if self.unit == "day":
            return start + timedelta(days=self.count)
        if self.unit == "week":
            return start + timedelta(weeks=self.count)
        months = start.year * 12 + start.month - 1 + self.count * (12 if self.unit == "year" else 1)
        year, month = divmod(months, 12)
        # The 31st of a month without one, and 29 February, fall on that month's last day.
        return date(year, month + 1, min(start.day, monthrange(year, month + 1)[1]))

    def __str__(self) -> str:
        unit = self.unit if self.count == 1 or self.unit == "weekday" else f"{self.count} {self.unit}s"
        return ("after " if self.from_done else "every ") + unit


def repeat_rule(text: str) -> Repeat | None:
    """The first repeat rule in a task's text that names a real interval."""
    found = []
    for emoji, pattern in ((False, EVERY), (True, EVERY_EMOJI)):
        for match in pattern.finditer(text):
            count = int(match[1 if emoji else 2] or 1)
            word = match[2 if emoji else 3].casefold()
            if count < 1:
                continue
            unit = (UNITS.get(word) or UNITS.get(word.removesuffix("s"))
                    or next((day for day in WEEKDAYS if word.removesuffix("s") in (day, day[:3])), None)
                    or ("weekday" if word.removesuffix("s") == "weekday" else None))
            if unit is None or (unit == "weekday" and count != 1):
                continue
            from_done = bool(match[3]) if emoji else match[1].casefold() == "after"
            found.append((match.start(), Repeat(count, unit, from_done, emoji)))
    return min(found, key=lambda item: item[0])[1] if found else None


def next_occurrence(text: str, today: date | None = None) -> tuple[str, str] | None:
    """For a repeating task's text, (the text once ticked, the text of the next one).

    The next one is due one interval after this one was due. A task with no
    due date, or one written with `after:` or `when done`, counts from today.
    Nothing else in the text changes.
    """
    rule = repeat_rule(text)
    if rule is None:
        return None
    today = today or date.today()
    open_text = DONE.sub("", text)
    due = _due_match(open_text)
    start = today if rule.from_done or due is None else date.fromisoformat(due[1])
    following = rule.after(start).isoformat()
    emoji = rule.emoji or "\U0001F4C5" in open_text
    if due is not None:
        upcoming = open_text[:due.start(1)] + following + open_text[due.end(1):]
    else:
        upcoming = open_text.rstrip() + (" \U0001F4C5 " if emoji else " due:") + following
    finished = open_text.rstrip() + (" \u2705 " if emoji else " done:") + today.isoformat()
    return finished, upcoming


@dataclass(frozen=True)
class Task:
    note_id: str
    note_title: str
    line: int
    text: str
    done: bool
    due: str | None
    repeat: str | None = None

    def reference(self, note_ref: str | None = None) -> str:
        return f"{note_ref or self.note_id}:{self.line}"

    def overdue(self, today: date | None = None) -> bool:
        return not self.done and self.due is not None and self.due < (today or date.today()).isoformat()


def _due_match(text: str) -> re.Match | None:
    for match in DUE.finditer(text):
        try:
            if date.fromisoformat(match[1]).isoformat() == match[1]:
                return match
        except ValueError:
            continue
    return None


def due_date(text: str) -> str | None:
    match = _due_match(text)
    return match[1] if match else None


def _task(note_id: str, title: str, line: int, text: str, done: bool) -> Task:
    rule = repeat_rule(text)
    return Task(note_id, title, line, text, done, due_date(text), str(rule) if rule else None)


def fenced_pairs(body: str) -> tuple[list[tuple[str, str]], set[int]]:
    """Line contents/endings together with their fenced-code rows."""
    pairs = split_lines(body)
    return pairs, fenced_rows([content for content, _ in pairs])


def task_lines(body: str):
    """(line number, line without its ending, ending, match) for each task outside fenced code.

    Lines follow str.splitlines, the same model as the editor, so line numbers
    match the rows shown in the app.
    """
    pairs, fenced = fenced_pairs(body)
    for row, (content, ending) in enumerate(pairs):
        if row not in fenced and (match := TASK.fullmatch(content)):
            yield row + 1, content, ending, match


def note_tasks(note) -> list[Task]:
    return [_task(note.id, note.title, number, match["text"].strip(), match["mark"] != " ")
            for number, _, _, match in task_lines(note.body)]


def gather(notes, *, include_done: bool = False, due_by: str | None = None) -> list[Task]:
    """Tasks from the given notes: dated tasks first by due date, then the rest in note order."""
    found = []
    for note in notes:
        if note.collection == "trash" or note.locked:
            continue
        found.extend(task for task in note_tasks(note)
                     if (include_done or not task.done) and (due_by is None or (task.due and task.due <= due_by)))
    return sorted(found, key=lambda task: (task.due is None, task.due or ""))


class Ticked(NamedTuple):
    body: str
    task: Task
    # The open task written above a repeating one that was just ticked.
    following: Task | None


def tick(body: str, line: int, done: bool, *, today: date | None = None) -> Ticked:
    """Check or uncheck the task on a line, keeping everything else byte for byte.

    Ticking an open task that repeats also writes the next one on the line
    above, and the ticked line moves down by one. Unticking removes the day a
    repeating task was marked done; it does not remove the task that came
    after it.
    """
    for number, _content, ending, match in task_lines(body):
        if number != line:
            continue
        lines = body.splitlines(keepends=True)
        text, following = match["text"], None
        repeats = next_occurrence(text, today) if done and match["mark"] == " " else None
        if repeats:
            text, upcoming = repeats
            lines.insert(number - 1, match["lead"] + " " + match["gap"] + upcoming + (ending or "\n"))
            following = _task("", "", number, upcoming.strip(), False)
            number += 1
        elif not done and repeat_rule(text):
            text = DONE.sub("", text)
        lines[number - 1] = match["lead"] + ("x" if done else " ") + match["gap"] + text + ending
        return Ticked("".join(lines), _task("", "", number, text.strip(), done), following)
    raise ValueError(f"Line {line} is not a task; run jotline tasks to see current line numbers")


def next_task_message(task: Task) -> str:
    return f"Repeats {task.repeat}. Next one is due {task.due}."


def set_done(body: str, line: int, done: bool) -> tuple[str, Task]:
    """`tick` for callers that only want the new text and the task that changed."""
    ticked = tick(body, line, done)
    return ticked.body, ticked.task


def parse_reference(value: str) -> tuple[str, int]:
    note, separator, line = value.rpartition(":")
    if not separator or not note or not line.isdigit() or int(line) < 1:
        raise ValueError("Name a task as NOTE:LINE, as printed by jotline tasks")
    return note, int(line)


def due_limit(value: str) -> str:
    ahead = {"today": 0, "tomorrow": 1, "week": 7}.get(value)
    if ahead is not None:
        return (date.today() + timedelta(days=ahead)).isoformat()
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise ValueError("Use a date like 2026-09-20, or today, tomorrow or week")


def short_ids(ids) -> dict[str, str]:
    """The shortest prefix of each ID (at least 8 characters) that no other ID shares."""
    ordered = sorted(set(ids))
    result = {}
    for index, note_id in enumerate(ordered):
        length = 8
        for neighbour in ordered[max(index - 1, 0):index] + ordered[index + 1:index + 2]:
            common = next((i for i, (a, b) in enumerate(zip(note_id, neighbour)) if a != b),
                          min(len(note_id), len(neighbour)))
            length = max(length, common + 1)
        result[note_id] = note_id[:length]
    return result
