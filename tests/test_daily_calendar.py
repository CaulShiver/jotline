"""The month calendar of daily logs."""
from collections import Counter
from datetime import date, timedelta

from jotline.app import Jotline
from jotline.calendar_ui import DailyCalendar, day_summary, month_grid, month_weeks, shift_month
from jotline.store import Vault, daily_id

TODAY = date(2026, 12, 14)


def test_weeks_start_on_monday_unless_asked():
    assert month_weeks(2026, 12)[0][0] == date(2026, 11, 30)
    assert month_weeks(2026, 12, sunday_first=True)[0][0] == date(2026, 11, 29)


def test_the_grid_marks_days_with_logs_without_relying_on_colour():
    grid = month_grid(TODAY, TODAY, {date(2026, 12, 1), TODAY})
    lines = grid.plain.splitlines()
    assert lines[0].strip() == 'December 2026'
    assert lines[1] == 'Mo  Tu  We  Th  Fr  Sa  Su'
    assert lines[2].startswith('30   1•  2   3 ')
    assert '14•' in lines[4]
    assert month_grid(TODAY, TODAY, set(), sunday_first=True).plain.splitlines()[1].startswith('Su  Mo')


def test_the_summary_says_what_the_grid_shows():
    logs, due = {TODAY}, Counter({'2026-12-14': 2, '2026-12-15': 1})
    assert day_summary(TODAY, TODAY, logs, due) == 'Monday 14 December 2026 · today · has a daily log · 2 tasks due'
    assert day_summary(TODAY + timedelta(days=1), TODAY, logs, due) == (
        'Tuesday 15 December 2026 · no daily log yet · Enter starts one · 1 task due')


def test_moving_a_month_keeps_the_day_or_takes_the_last_one():
    assert shift_month(date(2026, 12, 14), 1) == date(2027, 1, 14)
    assert shift_month(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert shift_month(date(2027, 1, 31), -2) == date(2026, 11, 30)
    assert shift_month(date(9999, 12, 31), 1) == date(9999, 12, 31)
    assert shift_month(date(1, 1, 1), -1) == date(1, 1, 1)


async def test_keys_move_by_day_week_and_month_and_enter_opens_that_day(tmp_path):
    vault = Vault(tmp_path)
    app = Jotline(vault)
    async with app.run_test(size=(110, 34)) as pilot:
        opened = []
        app.push_screen(DailyCalendar(TODAY, set(), today=TODAY), opened.append)
        await pilot.pause()
        screen = app.screen
        await pilot.press('right', 'down')
        assert screen.selected == date(2026, 12, 22)
        await pilot.press('left', 'up', 'k', 'h', 'j', 'l')
        assert screen.selected == TODAY
        await pilot.press('pagedown')
        assert screen.selected == date(2027, 1, 14)
        await pilot.press('pageup', 'pageup')
        assert screen.selected == date(2026, 11, 14)
        await pilot.press('t')
        assert screen.selected == TODAY
        await pilot.press('right', 'enter')
        await pilot.pause()
        assert opened == [date(2026, 12, 15)]


async def test_the_command_marks_this_workspaces_logs_and_opens_the_chosen_day(tmp_path):
    vault = Vault(tmp_path)
    today = date.today()
    earlier = today - timedelta(days=1)
    log = vault.daily(when=earlier)
    log.body += 'yesterday\n- [ ] follow up due:' + today.isoformat()
    vault.save(log)
    other = vault.new('# elsewhere', workspace='side')
    other.id = daily_id(today, 'side')
    vault.save(other)
    app = Jotline(vault)
    async with app.run_test(size=(110, 34)) as pilot:
        app.command('daily-calendar')
        await pilot.pause()
        screen = app.screen
        assert isinstance(screen, DailyCalendar)
        assert screen.logs == {earlier}
        assert screen.selected == today
        assert 'no daily log yet' in day_summary(screen.selected, screen.today, screen.logs, screen.due)
        assert screen.due == Counter({today.isoformat(): 1})
        await pilot.press('left', 'enter')
        await pilot.pause()
        assert app.current.id == log.id
        assert 'yesterday' in app.editor().text
        # Opened on a daily log, the calendar starts on that log's day.
        app.command('daily-calendar')
        await pilot.pause()
        assert app.screen.selected == earlier
        await pilot.press('escape')
        await pilot.pause()
        assert app.current.id == log.id


async def test_clicking_selects_and_clicking_again_opens(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        opened = []
        app.push_screen(DailyCalendar(TODAY, set(), today=TODAY), opened.append)
        await pilot.pause()
        screen = app.screen
        screen.clicked(4 * 2 + 1, 2 + 2)     # third column, third week: Wednesday 16
        assert screen.selected == date(2026, 12, 16)
        screen.clicked(3, 2)                 # the gap after a cell selects nothing
        screen.clicked(0, 0)                 # nor does the month name
        assert screen.selected == date(2026, 12, 16)
        screen.clicked(4 * 2, 2 + 2)
        await pilot.pause()
        assert opened == [date(2026, 12, 16)]


async def test_sunday_first_follows_the_setting(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        app.replace_settings(week_starts_sunday=True)
        app.command('daily-calendar')
        await pilot.pause()
        assert app.screen.sunday_first
        assert app.screen.query_one('#calendar-grid').render().plain.splitlines()[1].startswith('Su')
