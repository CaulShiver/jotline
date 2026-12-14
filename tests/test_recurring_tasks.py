"""Repeating tasks: the rule, the next date, and every place a task can be ticked."""
from datetime import date
import json
import os
import subprocess
import sys

import pytest

from jotline.app import Jotline
from jotline.outliner import Outline
from jotline.store import Vault
from jotline.tasks import Repeat, due_limit, next_occurrence, note_tasks, repeat_rule, set_done, tick

MONDAY = date(2026, 12, 14)


@pytest.mark.parametrize('text, rule', [
    ('Water plants every:3d', 'every 3 days'),
    ('Water plants every:3days', 'every 3 days'),
    ('Rent every:month due:2027-01-31', 'every month'),
    ('Review every:2weeks', 'every 2 weeks'),
    ('Taxes every:year', 'every year'),
    ('Standup every:weekday', 'every weekday'),
    ('Call Sam every:mon', 'every monday'),
    ('Call Sam every:Monday', 'every monday'),
    ('Filter after:2w', 'after 2 weeks'),
    ('Trash 🔁 every Sunday 📅 2026-12-13', 'every sunday'),
    ('Review 🔁 every 2 weeks when done', 'after 2 weeks'),
    ('Pay 🔁 every month 📅 2026-12-01', 'every month'),
])
def test_rules_are_read(text, rule):
    assert str(repeat_rule(text)) == rule


@pytest.mark.parametrize('text', [
    'Read everything', 'every:fortnight', 'every:0d', 'every:2weekdays', 'see every:week.', 'x`every:week',
    'whenever:week', '🔁 every so often',
])
def test_text_that_is_not_a_rule_is_left_alone(text):
    assert repeat_rule(text) is None
    assert next_occurrence(text, MONDAY) is None


@pytest.mark.parametrize('rule, start, expected', [
    (Repeat(1, 'day', False, False), date(2026, 12, 31), date(2027, 1, 1)),
    (Repeat(2, 'week', False, False), date(2026, 12, 14), date(2026, 12, 28)),
    (Repeat(1, 'month', False, False), date(2027, 1, 31), date(2027, 2, 28)),
    (Repeat(1, 'month', False, False), date(2026, 12, 15), date(2027, 1, 15)),
    (Repeat(1, 'year', False, False), date(2028, 2, 29), date(2029, 2, 28)),
    (Repeat(1, 'weekday', False, False), date(2026, 12, 18), date(2026, 12, 21)),  # Friday to Monday
    (Repeat(1, 'weekday', False, False), date(2026, 12, 14), date(2026, 12, 15)),
    (Repeat(1, 'monday', False, False), date(2026, 12, 14), date(2026, 12, 21)),   # never the same day
    (Repeat(1, 'sunday', False, False), date(2026, 12, 14), date(2026, 12, 20)),
    (Repeat(2, 'friday', False, False), date(2026, 12, 14), date(2026, 12, 25)),
])
def test_the_next_date(rule, start, expected):
    assert rule.after(start) == expected


def test_the_next_one_counts_from_the_due_date_not_from_today():
    done, upcoming = next_occurrence('Rent due:2026-12-01 every:month', MONDAY)
    assert done == 'Rent due:2026-12-01 every:month done:2026-12-14'
    assert upcoming == 'Rent due:2027-01-01 every:month'


def test_after_counts_from_the_day_it_is_ticked():
    assert next_occurrence('Filter due:2026-12-01 after:2weeks', MONDAY)[1] == 'Filter due:2026-12-28 after:2weeks'


def test_a_task_with_no_due_date_gains_one():
    assert next_occurrence('Water plants every:3d', MONDAY)[1] == 'Water plants every:3d due:2026-12-17'


def test_the_emoji_form_stays_in_the_emoji_form():
    done, upcoming = next_occurrence('Trash 🔁 every Sunday 📅 2026-12-13', MONDAY)
    assert done == 'Trash 🔁 every Sunday 📅 2026-12-13 ✅ 2026-12-14'
    assert upcoming == 'Trash 🔁 every Sunday 📅 2026-12-20'
    assert next_occurrence('Trash 🔁 every week', MONDAY)[1] == 'Trash 🔁 every week 📅 2026-12-21'


def test_ticking_writes_the_next_one_above_and_changes_nothing_else():
    body = '# Home\r\n\r\n  - [ ] Rent due:2026-12-01 every:month\r\n    - [ ] sub step\r\n- [ ] other'
    ticked = tick(body, 3, True, today=MONDAY)
    assert ticked.body == ('# Home\r\n\r\n  - [ ] Rent due:2027-01-01 every:month\r\n'
                           '  - [x] Rent due:2026-12-01 every:month done:2026-12-14\r\n'
                           '    - [ ] sub step\r\n- [ ] other')
    assert (ticked.task.line, ticked.task.done) == (4, True)
    assert (ticked.following.line, ticked.following.due, ticked.following.repeat) == (3, '2027-01-01', 'every month')


def test_a_last_line_without_an_ending_still_splits_into_two_lines():
    assert tick('- [ ] Water every:day', 1, True, today=MONDAY).body == (
        '- [ ] Water every:day due:2026-12-15\n- [x] Water every:day done:2026-12-14')


def test_unticking_removes_the_done_day_and_keeps_the_next_one():
    ticked = tick('- [ ] Water every:day\n', 1, True, today=MONDAY)
    undone = tick(ticked.body, 2, False)
    assert undone.body == '- [ ] Water every:day due:2026-12-15\n- [ ] Water every:day\n'
    assert undone.following is None


def test_ticking_a_ticked_task_again_does_not_repeat_it():
    body = '- [x] Water every:day done:2026-12-13\n'
    assert tick(body, 1, True, today=MONDAY).body == body


def test_a_task_that_does_not_repeat_is_ticked_byte_for_byte_as_before():
    body, task = set_done('- [ ] Call Sam due:2026-12-20  \n', 1, True)
    assert body == '- [x] Call Sam due:2026-12-20  \n'
    assert task.repeat is None
    assert set_done('- [x] note done:2026-01-01\n', 1, False)[0] == '- [ ] note done:2026-01-01\n'


def test_tasks_carry_their_rule(tmp_path):
    vault = Vault(tmp_path)
    note = vault.new('- [ ] Rent due:2026-12-01 every:month\n- [ ] once')
    assert [task.repeat for task in note_tasks(note)] == ['every month', None]


def test_due_limit_words():
    today = date.today()
    assert due_limit('today') == today.isoformat()
    assert (date.fromisoformat(due_limit('tomorrow')) - today).days == 1
    assert (date.fromisoformat(due_limit('week')) - today).days == 7
    with pytest.raises(ValueError, match='tomorrow or week'):
        due_limit('soon')


def run_cli(vault, *args):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path))
    return subprocess.run([sys.executable, '-m', 'jotline', '--vault', str(vault), *args],
                          capture_output=True, check=True, timeout=30, env=env, stdin=subprocess.DEVNULL)


def test_done_from_the_shell_prints_the_next_one(tmp_path):
    vault = Vault(tmp_path)
    note = vault.new('- [ ] Rent due:2026-12-01 every:month')
    vault.save(note)
    out = run_cli(tmp_path, 'done', note.id + ':1').stdout.decode().splitlines()
    assert out[0].startswith('[x]\tRent due:2026-12-01 every:month done:')
    assert out[1:] == ['[ ]\tRent due:2027-01-01 every:month']
    listed = json.loads(run_cli(tmp_path, 'tasks', '--json').stdout)
    assert [(task['line'], task['due'], task['repeat']) for task in listed] == [(1, '2027-01-01', 'every month')]


def test_the_outliner_adds_the_next_one_as_a_sibling_above():
    outline = Outline('- [ ] Water every:day due:2026-12-14\n  - can\n- other')
    outline.toggle_task(outline.roots[0])
    lines = outline.text.splitlines()
    assert lines[0] == '- [ ] Water every:day due:2026-12-15'
    assert lines[1].startswith('- [x] Water every:day due:2026-12-14 done:')
    assert lines[2:] == ['  - can', '- other']
    outline.toggle_task(outline.roots[1])
    assert outline.text.splitlines()[1] == '- [ ] Water every:day due:2026-12-14'


async def test_ctrl_l_ticks_a_repeating_task_and_keeps_the_cursor_on_it(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        editor = app.editor()
        editor.load_text('- [ ] Water every:day due:2026-12-14\nnext line')
        editor.move_cursor((0, 8))
        app.toggle_task()
        await pilot.pause()
        lines = editor.text.splitlines()
        assert lines[0] == '- [ ] Water every:day due:2026-12-15'
        assert lines[1].startswith('- [x] Water every:day due:2026-12-14 done:')
        assert lines[2] == 'next line'
        assert editor.cursor_location == (1, 8)
        assert app.dirty
        # One undo takes both lines back.
        editor.undo()
        assert editor.text == '- [ ] Water every:day due:2026-12-14\nnext line'


async def test_upcoming_lists_overdue_today_and_this_week_in_order(tmp_path):
    from datetime import timedelta
    today = date.today()
    day = lambda offset: (today + timedelta(days=offset)).isoformat()  # noqa: E731
    vault = Vault(tmp_path)
    note = vault.new('\n'.join(['# Chores', f'- [ ] far due:{day(8)}', f'- [ ] soon due:{day(3)} every:week',
                                f'- [ ] now due:{day(0)}', f'- [ ] late due:{day(-2)}', '- [ ] undated',
                                f'- [ ] next due:{day(1)}']))
    vault.save(note)
    app = Jotline(vault)
    async with app.run_test(size=(110, 34)) as pilot:
        app.command('tasks-upcoming')
        await pilot.pause()
        palette = app.screen
        labels = [label for _, label in palette.choices]
        assert [label.split(' · ')[1] for label in labels] == ['☐ late due:' + day(-2), '☐ now due:' + day(0),
                                                              '☐ next due:' + day(1),
                                                              f'☐ soon due:{day(3)} every:week']
        assert labels[0].startswith('Overdue 2 days · ')
        assert labels[1].startswith('Today · ') and labels[2].startswith('Tomorrow · ')
        assert ' · repeats every week · Chores' in labels[3]
        assert palette.heading == 'Upcoming tasks · 1 overdue · 1 today · 2 in the next 7 days'
        await pilot.press('enter')
        await pilot.pause()
        assert app.current.id == note.id
        assert app.editor().cursor_location[0] == 4


async def test_upcoming_with_nothing_due_says_so(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        app.command('tasks-upcoming')
        await pilot.pause()
        assert app.screen is app.screen_stack[0]
