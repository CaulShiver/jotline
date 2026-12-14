"""Notes that write another note's title without linking it, and turning one into a link."""
import json
import os
import subprocess
import sys

import pytest

from jotline.app import Jotline
from jotline.links import Mention, link_mention, mention_pattern, unlinked_mentions
from jotline.store import Vault


def saved(vault, body, **fields):
    note = vault.new(body)
    for name, value in fields.items():
        setattr(note, name, value)
    vault.save(note)
    return note


def mentions_of(vault, target):
    return unlinked_mentions(target, vault.workspace_notes(target.workspace))


def test_a_title_in_prose_is_found_once_per_note_with_its_line(tmp_path):
    vault = Vault(tmp_path)
    target = saved(vault, '# Project Atlas\n\nThe plan.')
    other = saved(vault, 'Monday\n\nTalked about project atlas today.\nProject Atlas again.')
    saved(vault, 'Unrelated\n\nNothing here.')
    found = mentions_of(vault, target)
    assert found == [Mention(other.id, 'Monday', 3, 13, 'project atlas', 'Talked about project atlas today.')]


@pytest.mark.parametrize('body', [
    'Log\n\nSee [[Project Atlas]] for it.',                 # already a link
    'Log\n\nSee [[abc123|Project Atlas]].',                  # a label of a link
    'Log\n\n`Project Atlas` is the codename.',               # code span
    'Log\n\n```\nProject Atlas\n```',                        # fenced code
    'Log\n\n[Project Atlas](https://example.com)',           # Markdown link text
    'Log\n\n[site](https://example.com/Project Atlas)',      # Markdown link target
    'Log\n\nProject Atlases and MyProject Atlas',            # part of a longer word
    'Project Atlas notes\n\nnothing below',                  # the other note's own title line
])
def test_text_that_must_not_be_wrapped_is_not_a_mention(tmp_path, body):
    vault = Vault(tmp_path)
    target = saved(vault, '# Project Atlas')
    saved(vault, body)
    assert mentions_of(vault, target) == []


def test_short_and_untitled_notes_have_no_mentions(tmp_path):
    assert mention_pattern('Go') is None
    assert mention_pattern('Untitled') is None
    assert mention_pattern('C++').search('we use C++ here')
    vault = Vault(tmp_path)
    target = saved(vault, 'It')
    saved(vault, 'Other\n\nIt is everywhere. It it it.')
    assert mentions_of(vault, target) == []


def test_trash_and_other_workspaces_are_not_searched(tmp_path):
    vault = Vault(tmp_path)
    target = saved(vault, '# Project Atlas')
    saved(vault, 'Gone\n\nProject Atlas', collection='trash')
    saved(vault, 'Elsewhere\n\nProject Atlas', workspace='side')
    assert mentions_of(vault, target) == []


def test_linking_keeps_the_words_as_written_and_every_other_byte(tmp_path):
    body = 'Monday\r\n\r\nTalked about project  atlas today.\r\n- [ ] Project Atlas\r\n'
    mention = Mention('n', 'Monday', 3, 13, 'project  atlas', '')
    assert link_mention(body, mention, 'abc123') == (
        'Monday\r\n\r\nTalked about [[abc123|project  atlas]] today.\r\n- [ ] Project Atlas\r\n')
    with pytest.raises(ValueError, match='no longer'):
        link_mention('Monday\n\nSomething else entirely here.', mention, 'abc123')
    with pytest.raises(ValueError, match='no longer'):
        link_mention('Monday', mention, 'abc123')


async def test_the_connections_panel_offers_mentions_and_enter_links_one(tmp_path):
    vault = Vault(tmp_path)
    target = saved(vault, '# Project Atlas\n\nThe plan.')
    first = saved(vault, 'Monday\n\nTalked about Project Atlas today.')
    second = saved(vault, 'Tuesday\n\nMore project atlas work.')
    app = Jotline(vault, initial_note=vault.read(target.id))
    async with app.run_test(size=(110, 34)) as pilot:
        app.action_backlinks()
        await pilot.pause()
        assert app.screen.choices == [
            ('mentions', '~ 2 notes mention this title without a link · Enter to review')]
        await pilot.press('enter')
        await pilot.pause()
        assert app.screen.heading == 'Unlinked mentions of “Project Atlas” · 2'
        labels = dict(app.screen.choices)
        assert labels[first.id] == 'Monday · line 3 · Talked about Project Atlas today.'
        await pilot.press(*'monday', 'enter')
        await pilot.pause()
        assert vault.read(first.id).body == f'Monday\n\nTalked about [[{target.id}|Project Atlas]] today.'
        # The rest are offered again, and the linked one is now an incoming link.
        assert [key for key, _ in app.screen.choices] == [second.id]
        await pilot.press('escape')
        await pilot.pause()
        assert [item.note_id for item in app.current_incoming()] == [first.id]
        assert app.current.id == target.id
        assert len(vault.history(first.id)) >= 1


async def test_a_note_that_changed_on_disk_is_not_rewritten(tmp_path):
    vault = Vault(tmp_path)
    target = saved(vault, '# Project Atlas')
    other = saved(vault, 'Monday\n\nTalked about Project Atlas today.')
    app = Jotline(vault, initial_note=vault.read(target.id))
    async with app.run_test(size=(110, 34)) as pilot:
        app.command('mentions')
        await pilot.pause()
        Vault(tmp_path).append_note(other.id, '\nlater edit', 'default')
        await pilot.press('enter')
        await pilot.pause()
        assert '[[' not in Vault(tmp_path).read(other.id).body
        # The list is read again from disk and still offers the mention.
        assert [key for key, _ in app.screen.choices] == [other.id]


async def test_no_mentions_says_so(tmp_path):
    vault = Vault(tmp_path)
    target = saved(vault, '# Project Atlas')
    app = Jotline(vault, initial_note=vault.read(target.id))
    async with app.run_test(size=(110, 34)) as pilot:
        app.command('mentions')
        await pilot.pause()
        assert len(app.screen_stack) == 1


def test_backlinks_lists_mentions_only_when_asked(tmp_path):
    vault = Vault(tmp_path)
    target = saved(vault, '# Project Atlas')
    other = saved(vault, 'Monday\n\nTalked about Project Atlas today.')
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path))

    def run(*args):
        return subprocess.run([sys.executable, '-m', 'jotline', '--vault', str(tmp_path), 'backlinks', target.id, *args],
                              capture_output=True, check=True, timeout=30, env=env).stdout.decode()

    assert run() == 'No links yet\n'
    assert run('--mentions') == f'~\t{other.id}:3\tMonday\tTalked about Project Atlas today.\n'
    assert 'mentions' not in json.loads(run('--json'))
    assert json.loads(run('--json', '--mentions'))['mentions'] == [
        {'id': other.id, 'title': 'Monday', 'line': 3, 'snippet': 'Talked about Project Atlas today.'}]
