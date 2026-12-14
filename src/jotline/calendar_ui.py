"""A month of daily logs: see which days have one, and open any day."""
from __future__ import annotations

from calendar import Calendar, day_abbr, month_name, monthrange
from collections import Counter
from datetime import date, timedelta

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widgets import Label, Static

from .modal import Modal
from .store import daily_date_from_id, daily_id
from .tasks import gather

CELL = 4  # Two digits, the log mark, a space.
LOG_MARK = "•"


def month_weeks(year: int, month: int, *, sunday_first: bool = False) -> list[list[date]]:
    return Calendar(firstweekday=6 if sunday_first else 0).monthdatescalendar(year, month)


def shift_month(day: date, months: int) -> date:
    """The same day of another month, or that month's last day when it is shorter."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    if not date.min.year <= year <= date.max.year:
        return day
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def month_grid(selected: date, today: date, logs: set[date], *, sunday_first: bool = False) -> Text:
    """The month as text. A day with a log carries a mark, so it does not depend on colour."""
    weeks = month_weeks(selected.year, selected.month, sunday_first=sunday_first)
    grid = Text(f"{month_name[selected.month]} {selected.year}".center(CELL * 7).rstrip() + "\n", style="bold")
    grid.append("".join(day_abbr[day.weekday()][:2].ljust(CELL) for day in weeks[0]).rstrip() + "\n", style="dim")
    for week in weeks:
        for day in week:
            style = []
            if day.month != selected.month:
                style.append("dim")
            elif day in logs:
                style.append("bold")
            if day == today:
                style.append("underline")
            if day == selected:
                style.append("reverse")
            grid.append(f"{day.day:>2}" + (LOG_MARK if day in logs else " "), style=" ".join(style))
            grid.append(" ")
        grid.append("\n")
    grid.rstrip()
    return grid


def day_summary(day: date, today: date, logs: set[date], due: Counter) -> str:
    """One line that says in words everything the grid shows about the selected day."""
    parts = [f"{day:%A} {day.day} {day:%B %Y}"]
    if day == today:
        parts.append("today")
    parts.append("has a daily log" if day in logs else "no daily log yet · Enter starts one")
    if count := due.get(day.isoformat()):
        parts.append(f"{count} task{'' if count == 1 else 's'} due")
    return " · ".join(parts)


class MonthGrid(Static):
    """Click a day to select it; click the selected day to open it."""

    def on_click(self, event: events.Click) -> None:
        event.stop()
        self.screen.clicked(event.x, event.y)


class DailyCalendar(Modal[date | None]):
    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("enter", "open", "Open"),
        Binding("left,h", "move(-1)", "Previous day", show=False),
        Binding("right,l", "move(1)", "Next day", show=False),
        Binding("up,k", "move(-7)", "Previous week", show=False),
        Binding("down,j", "move(7)", "Next week", show=False),
        Binding("pageup,left_square_bracket", "month(-1)", "Previous month", show=False),
        Binding("pagedown,right_square_bracket", "month(1)", "Next month", show=False),
        Binding("t", "today", "Today", show=False),
    ]
    CSS = """
    #calendar { width: 58; max-width: 96%; height: auto; }
    #calendar-title { color: $accent; margin-bottom: 1; }
    #calendar-grid { height: 8; margin: 0 11; }
    #calendar-day { margin-top: 1; }
    #calendar-help { color: $text-muted; margin-top: 1; }
    """

    def __init__(self, selected: date, logs: set[date], due: Counter | None = None, *,
                 sunday_first: bool = False, today: date | None = None):
        super().__init__()
        self.selected = selected
        self.logs = logs
        self.due = due or Counter()
        self.sunday_first = sunday_first
        self.today = today or date.today()

    def compose(self) -> ComposeResult:
        with Vertical(id="calendar", classes="dialog"):
            yield Label("Daily logs", id="calendar-title")
            yield MonthGrid("", id="calendar-grid")
            yield Static("", id="calendar-day", markup=False)
            yield Static("←→↑↓ day · PgUp PgDn month · T today · Enter open\n"
                         + LOG_MARK + " marks a day that has a log · Esc cancel", id="calendar-help", markup=False)

    def on_mount(self) -> None:
        self.show()

    def show(self) -> None:
        self.query_one("#calendar-grid", Static).update(
            month_grid(self.selected, self.today, self.logs, sunday_first=self.sunday_first))
        self.query_one("#calendar-day", Static).update(day_summary(self.selected, self.today, self.logs, self.due))

    def select(self, day: date) -> None:
        self.selected = day
        self.show()

    def action_move(self, days: int) -> None:
        try:
            self.select(self.selected + timedelta(days=days))
        except OverflowError:
            pass

    def action_month(self, months: int) -> None:
        self.select(shift_month(self.selected, months))

    def action_today(self) -> None:
        self.select(self.today)

    def action_open(self) -> None:
        self.dismiss(self.selected)

    def clicked(self, x: int, y: int) -> None:
        weeks = month_weeks(self.selected.year, self.selected.month, sunday_first=self.sunday_first)
        row, column = y - 2, x // CELL
        if not (0 <= row < len(weeks) and 0 <= column < 7 and x % CELL < CELL - 1):
            return
        day = weeks[row][column]
        if day == self.selected:
            self.action_open()
        else:
            self.select(day)


class DailyCalendarCommands:
    """Bound onto Jotline; not inherited."""

    def calendar_commands(self, Command):
        return [Command("daily-calendar", "Daily log calendar · pick a day from the month",
                        self.action_daily_calendar, "daily_calendar")]

    def action_daily_calendar(self) -> None:
        self.capture_current_buffer()
        notes = self.vault.workspace_notes(self.workspace)
        logs = {day for note in notes
                if (day := daily_date_from_id(note.id)) and note.id == daily_id(day, self.workspace)}
        due = Counter(task.due for task in gather(notes) if task.due)
        start = daily_date_from_id(self.current.id) or date.today()
        self.push_screen(DailyCalendar(start, logs, due, sunday_first=self.settings.week_starts_sunday),
                         lambda day: self.open_daily(day) if day else None)
