"""The open note shows what is on disk while nothing typed here is unsaved."""
from textual.css.query import NoMatches

from jotline.app import Jotline
from jotline.store import Vault


async def saved_note(app, pilot, text):
    await pilot.press(*text)
    await pilot.pause()
    assert app.save_current(explicit=True)
    app.poll_open_note()
    return app.vault.file(app.current.id)


async def test_a_change_from_another_process_appears_in_the_editor(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        path = await saved_note(app, pilot, 'first')
        Vault(tmp_path).append_note(app.current.id, 'added from the shell', 'default')
        assert 'added from the shell' in path.read_text()
        app.poll_open_note()
        await pilot.pause()
        assert app.editor().text == 'firstadded from the shell'
        assert app.current.body == app.editor().text
        assert not app.dirty
        # The next save is an ordinary save, not a conflict.
        await pilot.press('!')
        await pilot.pause()
        assert app.save_current(explicit=True)
        assert 'added from the shell' in path.read_text()


async def test_unsaved_text_is_never_replaced(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        await saved_note(app, pilot, 'first')
        # On a slow machine autosave would write ' mine' first, and then there
        # is no unsaved text left to protect.
        app.autosave_timer.stop()
        await pilot.press(*' mine')
        await pilot.pause()
        Vault(tmp_path).append_note(app.current.id, 'theirs', 'default')
        app.poll_open_note()
        await pilot.pause()
        assert app.editor().text == 'first mine'
        assert app.dirty


async def test_the_cursor_and_the_focus_stay_where_they_were(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        await saved_note(app, pilot, 'one two')
        app.editor().move_cursor((0, 3))
        app.action_search()
        await pilot.pause()
        search = app.focused
        assert search.id == 'search'
        Vault(tmp_path).append_note(app.current.id, 'three', 'default')
        app.poll_open_note()
        await pilot.pause()
        assert app.editor().text.endswith('three')
        assert app.editor().cursor_location == (0, 3)
        assert app.focused is search


async def test_a_shorter_file_clamps_the_cursor(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        await saved_note(app, pilot, 'a long first line')
        Vault(tmp_path).update_body(app.current.id, 'default', lambda body: 'short')
        app.poll_open_note()
        await pilot.pause()
        assert app.editor().text == 'short'
        assert app.editor().cursor_location == (0, 5)


async def test_a_removed_file_keeps_the_text_and_says_so(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        path = await saved_note(app, pilot, 'keep me')
        path.unlink()
        app.poll_open_note()
        await pilot.pause()
        assert app.editor().text == 'keep me'
        assert 'removed outside Jotline' in app._status_message


async def test_an_unreadable_change_keeps_the_text(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        path = await saved_note(app, pilot, 'keep me')
        path.write_bytes(b'\xff\xfe broken')
        app.poll_open_note()
        await pilot.pause()
        assert app.editor().text == 'keep me'
        assert 'could not be read' in app._status_message


async def test_nothing_reloads_under_a_dialog(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        await saved_note(app, pilot, 'first')
        app.action_commands()
        await pilot.pause()
        Vault(tmp_path).append_note(app.current.id, 'later', 'default')
        app.poll_open_note()
        assert app.editor().text == 'first'
        await pilot.press('escape')
        await pilot.pause()
        app.poll_open_note()
        await pilot.pause()
        assert app.editor().text.endswith('later')


async def test_a_poll_that_fires_while_the_app_closes_does_nothing(tmp_path, monkeypatch):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        await saved_note(app, pilot, 'first')
        Vault(tmp_path).append_note(app.current.id, 'added from the shell', 'default')

        def gone(*_arguments):
            raise NoMatches('the widgets are removed before the timers stop')

        # Closing marks the app as stopped, removes the widgets and only then
        # stops the timers, so a poll can tick once more in between.
        with monkeypatch.context() as closing:
            closing.setattr(Jotline, 'is_running', False)
            closing.setattr(app, 'query_one', gone)
            app.poll_visible_notes()
            app.poll_open_note()
        assert app.is_running
