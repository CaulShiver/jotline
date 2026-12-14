"""Vim-style keys in the note editor: motions, operators, counts, text objects, visual, repeat and undo."""
import re
from types import SimpleNamespace

from jotline import vim
from jotline.app import Jotline
from jotline.modal import Palette, TextPrompt
from jotline.settings import Settings
from jotline.store import Vault
from jotline.vim import (bracket_object, find_character, first_nonblank, join_lines, matching_bracket,
                         paragraph_edge, paragraph_rows, quote_object, word_back, word_end, word_forward,
                         word_object)

NAMES = {"<esc>": "escape", "<cr>": "enter", "<bs>": "backspace", "<del>": "delete", "<tab>": "tab"}


def split(keys):
    return [NAMES.get(part, part) for part in re.findall(r"<[a-z]+>|.", keys, re.S)]


async def start(pilot, app, text, cursor=(0, 0)):
    editor = app.editor()
    editor.set_vim(True)
    editor.load_text(text)
    editor.move_cursor(cursor)
    await pilot.pause()
    return editor


async def type_keys(pilot, keys):
    await pilot.press(*split(keys))
    await pilot.pause()


async def feed(pilot, editor, keys):
    """The same keys without a screen update between each: straight to the key handler, as _on_key does.

    A key the handler leaves alone (text typed in insert mode) goes through the app as usual.
    """
    for token in split(keys):
        event = SimpleNamespace(key=token, character=token if len(token) == 1 else None,
                                is_printable=len(token) == 1)
        if editor.vim.handle(event):
            continue
        if len(token) == 1:
            # What TextArea does with a printable key.
            editor._replace_via_keyboard(token, *editor.selection)
        else:
            await pilot.press(token)
    await pilot.pause()


# Text, cursor, keys typed, text afterwards, cursor afterwards. Every row ends in normal mode.
CASES = [
    ("one two three", (0, 0), "dw", "two three", (0, 0)),
    ("one two three", (0, 0), "d2w", "three", (0, 0)),
    ("one two three", (0, 0), "2dw", "three", (0, 0)),
    ("one two three", (0, 4), "cwTWO<esc>", "one TWO three", (0, 6)),
    ("one two three", (0, 5), "ciwX<esc>", "one X three", (0, 4)),
    ("one two three", (0, 5), "daw", "one three", (0, 4)),
    ("one\ntwo\nthree", (0, 1), "dd", "two\nthree", (0, 0)),
    ("one\ntwo\nthree", (0, 1), "2dd", "three", (0, 0)),
    ("one\ntwo\nthree", (2, 1), "dd", "one\ntwo", (1, 0)),
    ("one\ntwo\nthree", (1, 1), "dj", "one", (0, 0)),
    ("one\ntwo\nthree", (0, 0), "yyjp", "one\ntwo\none\nthree", (2, 0)),
    ("one\ntwo\nthree", (0, 0), "yyjP", "one\none\ntwo\nthree", (1, 0)),
    ("one two", (0, 0), "ywP", "one one two", (0, 3)),
    ("one two", (0, 0), "x", "ne two", (0, 0)),
    ("one two", (0, 6), "x", "one tw", (0, 5)),
    ("one two", (0, 3), "D", "one", (0, 2)),
    ("one two", (0, 4), "Cx<esc>", "one x", (0, 4)),
    ("one two", (0, 0), "A!<esc>", "one two!", (0, 7)),
    ("  one", (0, 4), "Ix<esc>", "  xone", (0, 2)),
    ("one", (0, 0), "otwo<esc>", "one\ntwo", (1, 2)),
    ("  one", (0, 0), "otwo<esc>", "  one\n  two", (1, 4)),
    ("one", (0, 0), "Ozero<esc>", "zero\none", (0, 3)),
    ("abc", (0, 0), "rx", "xbc", (0, 0)),
    ("abc", (0, 0), "3rx", "xxx", (0, 2)),
    ("abc", (0, 0), "~~", "ABc", (0, 2)),
    ("one\n  two\nthree", (0, 0), "J", "one two\nthree", (0, 3)),
    ("one\ntwo\nthree", (0, 0), "3J", "one two three", (0, 7)),
    ("one\ntwo", (0, 0), ">>", "  one\ntwo", (0, 2)),
    ("  one\n  two", (0, 0), "<j", "one\ntwo", (0, 0)),
    ("a (b c) d", (0, 4), "di(", "a () d", (0, 3)),
    ("a (b c) d", (0, 4), "da(", "a  d", (0, 2)),
    ('say "hi there" ok', (0, 6), 'ci"yo<esc>', 'say "yo" ok', (0, 6)),
    ("x = [1, 2]", (0, 0), "di[", "x = []", (0, 5)),
    ("one two three", (0, 0), "fwD", "one t", (0, 4)),
    ("one two three", (0, 0), "dtw", "wo three", (0, 0)),
    ("one two three", (0, 12), "dFt", "one two e", (0, 8)),
    ("a b c d", (0, 0), "dwdw..", "", (0, 0)),
    ("one two three", (0, 0), "dw.", "three", (0, 0)),
    ("a1 a2 a3", (0, 0), "cwx<esc>w.w.", "x x x", (0, 4)),
    ("one\ntwo\nthree", (0, 0), "Ax<esc>j.j.", "onex\ntwox\nthreex", (2, 5)),
    ("one two", (0, 0), "dwu", "one two", (0, 0)),
    ("one two", (0, 0), "cwxyz<esc>u", "one two", (0, 0)),
    ("one two", (0, 0), "dwuU", "two", (0, 0)),
    ("one\ntwo\nthree", (0, 0), "Vjd", "three", (0, 0)),
    ("one two three", (0, 0), "vwd", "wo three", (0, 0)),
    ("one two three", (0, 0), "ved", " two three", (0, 0)),
    ("one two three", (0, 4), "viwcX<esc>", "one X three", (0, 4)),
    ("one two three", (0, 0), "veyw", "one two three", (0, 4)),
    ("one two", (0, 0), "yiwwviwp", "one one", (0, 4)),
    ("one\n\ntwo\nthree\n\nfour", (2, 0), "dap", "one\n\nfour", (2, 0)),
    ("one\n\ntwo\nthree\n\nfour", (2, 0), "dip", "one\n\n\nfour", (2, 0)),
    ("one\ntwo\nthree", (0, 0), "Gdd", "one\ntwo", (1, 0)),
    ("one\ntwo\nthree", (2, 0), "ggdd", "two\nthree", (0, 0)),
    ("one\ntwo\nthree", (0, 0), "dG", "", (0, 0)),
    ("one\ntwo\nthree", (2, 0), "dgg", "", (0, 0)),
    ("one\ntwo\nthree", (0, 0), "2Gdd", "one\nthree", (1, 0)),
    ("if (a[1]) {x}", (0, 3), "d%", "if  {x}", (0, 3)),
    ("one two", (0, 0), "$x", "one tw", (0, 5)),
    ("one two", (0, 6), "0x", "ne two", (0, 0)),
    ("one two", (0, 6), "bx", "one wo", (0, 4)),
    ("one two", (0, 0), "ex", "on two", (0, 2)),
    ("one\ntwo", (0, 0), "jx", "one\nwo", (1, 0)),
    ("one\ntwo", (0, 0), "<cr>x", "one\nwo", (1, 0)),
    ("one two", (0, 0), "lllx", "onetwo", (0, 3)),
    ("one two", (0, 4), "hx", "onetwo", (0, 3)),
    ("one two", (0, 4), "<bs>x", "onetwo", (0, 3)),
    ("one two", (0, 0), "sX<esc>", "Xne two", (0, 0)),
    ("one\ntwo", (0, 0), "Sx<esc>", "x\ntwo", (0, 0)),
    ("one\ntwo", (0, 0), "ccx<esc>", "x\ntwo", (0, 0)),
    ("one two", (0, 0), "ix<esc>", "xone two", (0, 0)),
    ("one two", (0, 0), "ax<esc>", "oxne two", (0, 1)),
    ("one two", (0, 0), "dwP", "one two", (0, 3)),
    ("one two", (0, 0), "xp", "noe two", (0, 1)),
    ("one\ntwo", (0, 0), "ddp", "two\none", (1, 0)),
    ("one two", (0, 0), "yw3p", "oone one one ne two", (0, 12)),
    ("a\n\nb", (0, 0), "}dd", "a\nb", (1, 0)),
    ("one, two", (0, 0), "dW", "two", (0, 0)),
    ("one two", (0, 0), "d$", "", (0, 0)),
    ("one two", (0, 4), "d0", "two", (0, 0)),
    ("one two three", (0, 0), "2fex", "one two thre", (0, 11)),
    ("one two three", (0, 0), "fe;x", "one two thre", (0, 11)),
    ("one two three", (0, 0), "te;x", "one two thee", (0, 10)),
    ("one two three", (0, 12), "Fe,x", "one two thre", (0, 11)),
]


async def test_normal_mode_commands_edit_the_text_as_vim_does(tmp_path):
    app = Jotline(Vault(tmp_path))
    wrong = []
    async with app.run_test(size=(110, 34)) as pilot:
        for text, cursor, keys, want, at in CASES:
            editor = await start(pilot, app, text, cursor)
            await feed(pilot, editor, keys)
            got = (editor.text, editor.cursor_location, editor.vim.mode)
            if got != (want, at, "NORMAL"):
                wrong.append((text, cursor, keys, got, (want, at)))
    assert wrong == []


def test_word_motions_cross_lines_and_treat_an_empty_line_as_a_word():
    lines = ["one, two", "", "  three"]
    assert word_forward(lines, 0, 0) == (0, 3)
    assert word_forward(lines, 0, 3) == (0, 5)
    assert word_forward(lines, 0, 0, big=True) == (0, 5)
    assert word_forward(lines, 0, 5) == (1, 0)
    assert word_forward(lines, 1, 0) == (2, 2)
    assert word_forward(lines, 2, 2) == (2, 7)
    assert word_back(lines, 2, 2) == (1, 0)
    assert word_back(lines, 1, 0) == (0, 5)
    assert word_back(lines, 0, 5) == (0, 3)
    assert word_back(lines, 0, 0) == (0, 0)
    assert word_end(lines, 0, 0) == (0, 2)
    assert word_end(lines, 0, 2) == (0, 3)
    assert word_end(lines, 0, 7) == (2, 6)
    assert word_end(lines, 2, 6) == (2, 6)


def test_line_helpers():
    assert first_nonblank("  \tx") == 3 and first_nonblank("   ") == 0 and first_nonblank("") == 0
    assert find_character("a.b.c.", 0, ".", forward=True, till=False) == 1
    assert find_character("a.b.c.", 0, ".", forward=True, till=False, count=3) == 5
    assert find_character("a.b.c.", 0, ".", forward=True, till=False, count=4) is None
    assert find_character("a.b.c.", 0, ".", forward=True, till=True) == 0
    assert find_character("a.b.c.", 0, ".", forward=True, till=True, repeated=True) == 2
    assert find_character("a.b.c.", 5, ".", forward=False, till=False) == 3
    assert find_character("a.b.c.", 4, ".", forward=False, till=True) == 4
    assert find_character("a.b.c.", 4, ".", forward=False, till=True, repeated=True) == 2
    assert join_lines(["one", "  two", "", ")"]) == ("one two)", 7)
    assert join_lines(["one  ", "two"]) == ("one two", 3)


def test_paragraph_motion_and_object():
    lines = ["a", "b", "", "", "c", ""]
    assert paragraph_edge(lines, 0, True) == (2, 0)
    assert paragraph_edge(lines, 2, True) == (5, 0)
    assert paragraph_edge(lines, 5, True) == (5, 0)
    assert paragraph_edge(lines, 4, False) == (3, 0)
    assert paragraph_edge(lines, 1, False) == (0, 0)
    assert paragraph_rows(lines, 1, around=False) == (0, 1)
    assert paragraph_rows(lines, 1, around=True) == (0, 3)
    assert paragraph_rows(lines, 2, around=False) == (2, 3)
    assert paragraph_rows(lines, 4, around=True) == (4, 5)
    assert paragraph_rows(["x", "", "y"], 2, around=True) == (1, 2)


def test_brackets_match_across_lines_and_nesting():
    lines = ["f(a, [b, (c)],", "  d) {", "}"]
    assert matching_bracket(lines, 0, 0) == (1, 3)
    assert matching_bracket(lines, 1, 3) == (0, 1)
    assert matching_bracket(lines, 0, 5) == (0, 12)
    assert matching_bracket(lines, 1, 4) == (2, 0)
    assert matching_bracket(["no brackets"], 0, 0) is None
    assert matching_bracket(["(unclosed"], 0, 0) is None
    assert bracket_object(lines, 0, 10, "(", around=False) == ((0, 10), (0, 11))
    assert bracket_object(lines, 0, 6, "(", around=True) == ((0, 1), (1, 4))
    assert bracket_object(lines, 0, 6, "[", around=False) == ((0, 6), (0, 12))
    assert bracket_object(["x = call(arg)"], 0, 0, "(", around=False) == ((0, 9), (0, 12))
    assert bracket_object(["no brackets"], 0, 3, "(", around=False) is None


def test_word_and_quote_objects():
    lines = ["one  two, three"]
    assert word_object(lines, 0, 5, around=False) == ((0, 5), (0, 8))
    assert word_object(lines, 0, 5, around=True) == ((0, 3), (0, 8))
    assert word_object(lines, 0, 0, around=True) == ((0, 0), (0, 5))
    assert word_object(lines, 0, 3, around=False) == ((0, 3), (0, 5))
    assert word_object(lines, 0, 5, around=False, big=True) == ((0, 5), (0, 9))
    assert word_object([""], 0, 0, around=True) == ((0, 0), (0, 0))
    quoted = ['say "a \\" b" and "c"']
    assert quote_object(quoted, 0, 6, '"', around=False) == ((0, 5), (0, 11))
    assert quote_object(quoted, 0, 0, '"', around=False) == ((0, 5), (0, 11))
    assert quote_object(quoted, 0, 6, '"', around=True) == ((0, 4), (0, 13))
    assert quote_object(quoted, 0, 15, '"', around=True) == ((0, 16), (0, 20))
    assert quote_object(["none here"], 0, 0, '"', around=False) is None


async def test_one_command_is_one_undo_step_and_redo_brings_it_back(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        editor = await start(pilot, app, "one\ntwo\nthree\nfour")
        await type_keys(pilot, "3dd")
        assert editor.text == "four"
        await type_keys(pilot, "u")
        assert editor.text == "one\ntwo\nthree\nfour"
        await type_keys(pilot, "U")
        assert editor.text == "four"

        editor = await start(pilot, app, "alpha beta")
        await type_keys(pilot, "cwa longer one<esc>wcwB<esc>")
        assert editor.text == "a longer one B"
        await type_keys(pilot, "u")
        assert editor.text == "a longer one beta"
        await type_keys(pilot, "u")
        assert editor.text == "alpha beta"
        await type_keys(pilot, "2U")
        assert editor.text == "a longer one B"

        editor = await start(pilot, app, "x")
        await type_keys(pilot, "ofirst<cr>second<esc>")
        assert editor.text == "x\nfirst\nsecond"
        await type_keys(pilot, "u")
        assert editor.text == "x"


async def test_dot_repeats_the_last_change_with_its_typed_text(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        editor = await start(pilot, app, "a\nb\nc")
        await type_keys(pilot, "A;<esc>j.j.")
        assert editor.text == "a;\nb;\nc;"
        # The whole repeat is one undo step, and a motion or a yank in between does not replace it.
        await type_keys(pilot, "u")
        assert editor.text == "a;\nb;\nc"
        await type_keys(pilot, "ggyy.")
        assert editor.text == "a;;\nb;\nc"

        editor = await start(pilot, app, "1\n2\n3\n4\n5\n6")
        await type_keys(pilot, "dd3.")
        assert editor.text == "5\n6"

        editor = await start(pilot, app, "x")
        await type_keys(pilot, "onew line<esc>.")
        assert editor.text == "x\nnew line\nnew line"
        # A change made in visual mode leaves the last normal-mode change in place.
        await type_keys(pilot, "ggvd.")
        assert editor.text == "\nnew line\nnew line\nnew line"


async def test_visual_modes_select_and_act(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        editor = await start(pilot, app, "one two three\nfour five")
        await type_keys(pilot, "v")
        assert editor.vim.mode == "VISUAL" and "VISUAL" in str(app.query_one("#status").render())
        await type_keys(pilot, "e")
        assert editor.selected_text == "on" and editor.cursor_location == (0, 2)
        await type_keys(pilot, "o")
        assert editor.cursor_location == (0, 0)
        await type_keys(pilot, "<esc>")
        assert editor.vim.mode == "NORMAL" and editor.selection.is_empty

        await type_keys(pilot, "wviwy")
        assert editor.vim.register == ("two", False) and app.clipboard == "two"
        assert editor.cursor_location == (0, 4)
        await type_keys(pilot, "Vjy")
        assert editor.vim.register == ("one two three\nfour five", True)
        await type_keys(pilot, "vV")
        assert editor.vim.mode == "V-LINE"
        await type_keys(pilot, "V")
        assert editor.vim.mode == "NORMAL"
        await type_keys(pilot, "V>")
        assert editor.text == "  one two three\nfour five"
        await type_keys(pilot, "jV~")
        assert editor.text == "  one two three\nFOUR FIVE"
        await type_keys(pilot, "ggVjJ")
        assert editor.text == "  one two three FOUR FIVE"
        await type_keys(pilot, "0wvt d")
        assert editor.text == "   two three FOUR FIVE"


async def test_a_mouse_or_shift_selection_is_taken_over_as_visual(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        editor = await start(pilot, app, "one two three")
        editor.move_cursor((0, 4))
        editor.move_cursor((0, 7), select=True)
        await type_keys(pilot, "d")
        assert editor.text == "one  three" and editor.vim.mode == "NORMAL"
        # Arrow keys are Jotline's, not Vim's; using one in visual mode drops the selection cleanly.
        await type_keys(pilot, "v")
        await pilot.press("right")
        await type_keys(pilot, "x")
        assert editor.text == "one  hree"
        assert editor.vim.mode == "NORMAL"


async def test_insert_mode_types_normally_and_escape_returns(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        editor = app.editor()
        editor.set_vim(True)
        editor.load_text("")
        await pilot.pause()
        # An empty note is ready to type in; a note with text opens in normal mode.
        assert editor.vim.mode == "INSERT"
        await type_keys(pilot, "idea: dd 3w<esc>")
        assert editor.text == "idea: dd 3w" and editor.vim.mode == "NORMAL"
        assert editor.cursor_location == (0, 10)
        assert app.focused is editor
        await type_keys(pilot, "<esc><esc>")
        assert app.focused is editor and editor.text == "idea: dd 3w"
        # Keys that mean nothing in normal mode change nothing.
        await type_keys(pilot, "qQé&")
        assert editor.text == "idea: dd 3w" and editor.vim.mode == "NORMAL"
        await type_keys(pilot, "i<esc>i<esc>")
        assert editor.cursor_location == (0, 8)


async def test_counts_and_pending_keys_show_in_the_status_line(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        editor = await start(pilot, app, "one two three four five")
        status = app.query_one("#status")
        await type_keys(pilot, "2d")
        assert str(status.render()).startswith("NORMAL 2d")
        await type_keys(pilot, "3")
        assert editor.vim.label == "NORMAL 2d3"
        await type_keys(pilot, "<esc>")
        assert editor.vim.label == "NORMAL" and editor.text == "one two three four five"
        await type_keys(pilot, "dq")
        assert editor.vim.label == "NORMAL" and editor.text == "one two three four five"
        await type_keys(pilot, "dy")
        assert editor.vim.label == "NORMAL" and editor.text == "one two three four five"
        await type_keys(pilot, "i")
        assert str(status.render()).startswith("INSERT")
        editor.set_vim(False)
        app.vim_changed()
        assert not str(status.render()).startswith(("INSERT", "NORMAL"))


async def test_motions_move_without_changing_text(tmp_path):
    app = Jotline(Vault(tmp_path))
    text = "alpha beta\n\n  gamma (delta) epsilon\nzeta"
    async with app.run_test(size=(110, 34)) as pilot:
        editor = await start(pilot, app, text)
        for keys, where in (("w", (0, 6)), ("$", (0, 9)), ("j", (1, 0)), ("j", (2, 9)), ("^", (2, 2)),
                            ("f(", (2, 8)), ("%", (2, 14)), ("%", (2, 8)), ("G", (3, 0)), ("gg", (0, 0)),
                            ("3G", (2, 2)), ("}", (3, 3)), ("{", (1, 0)), ("{", (0, 0)), ("2w", (1, 0)),
                            ("-", (0, 0)), ("+", (1, 0)), ("3|", (1, 0)), ("jE", (2, 6)), ("B", (2, 2)),
                            ("W", (2, 8)), ("2j", (3, 3)), ("kk", (1, 0)), ("k", (0, 8)), ("5l", (0, 9)),
                            ("9h", (0, 0)), ("9l", (0, 9)), ("0", (0, 0)), ("9j", (3, 0)), ("zz", (3, 0))):
            await feed(pilot, editor, keys)
            assert (keys, editor.cursor_location) == (keys, where)
        assert editor.text == text and editor.selection.is_empty


async def test_search_moves_through_matches_and_wraps(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        editor = await start(pilot, app, "Tea and tea\nmore TEA here\nno match")
        await type_keys(pilot, "/")
        assert isinstance(app.screen, TextPrompt)
        await type_keys(pilot, "tea<cr>")
        assert editor.cursor_location == (0, 8)
        await type_keys(pilot, "n")
        assert editor.cursor_location == (1, 5)
        await type_keys(pilot, "n")
        assert editor.cursor_location == (0, 0)
        await type_keys(pilot, "N")
        assert editor.cursor_location == (1, 5)
        await type_keys(pilot, "2N")
        assert editor.cursor_location == (0, 0)
        await type_keys(pilot, "jw*")
        assert editor.vim.last_search == "TEA" and editor.cursor_location == (1, 5)
        shown = []
        app.notify = lambda message, **options: shown.append(message)
        editor.vim.last_search = "absent"
        await type_keys(pilot, "n")
        assert editor.cursor_location == (1, 5) and "not in this note" in shown[-1]


async def test_jotline_keys_still_work_and_colon_opens_the_command_list(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        editor = await start(pilot, app, "one two")
        await type_keys(pilot, ":")
        assert isinstance(app.screen, Palette)
        await pilot.press("escape")
        await pilot.pause()
        await pilot.press("ctrl+p")
        await pilot.pause()
        assert isinstance(app.screen, Palette)
        await pilot.press("escape")
        await pilot.pause()
        # Arrows and Ctrl+Z are the editor's own keys in every mode.
        await pilot.press("right", "right")
        assert editor.cursor_location == (0, 2)
        await type_keys(pilot, "x")
        await pilot.press("ctrl+z")
        await pilot.pause()
        assert editor.text == "one two"


async def test_a_locked_editor_can_be_read_and_copied_from_but_not_changed(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        editor = await start(pilot, app, "one two\nthree")
        editor.read_only = True
        await type_keys(pilot, "wdwxpJ~ccoix.rzVd")
        await type_keys(pilot, "<esc>ggwyiw")
        assert editor.text == "one two\nthree"
        assert editor.vim.register == ("two", False) and editor.vim.mode == "NORMAL"


async def test_a_paste_that_would_pass_the_size_limit_is_refused(tmp_path, monkeypatch):
    from jotline import limits
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        editor = await start(pilot, app, "0123456789")
        shown = []
        app.notify = lambda message, **options: shown.append(message)
        monkeypatch.setattr(limits, "EDIT_LIMIT_BYTES", 25)
        await type_keys(pilot, "yyp")
        assert editor.text == "0123456789\n0123456789"
        await type_keys(pilot, "p")
        assert editor.text == "0123456789\n0123456789" and "size limit" in shown[-1]


async def test_the_setting_turns_vim_keys_on_and_loading_a_note_starts_in_normal_mode(tmp_path):
    vault = Vault(tmp_path)
    note = vault.new("first line\nsecond")
    vault.save(note)
    settings = Settings(vim_keys=True)
    settings.save(tmp_path / ".jotline-settings.json")
    app = Jotline(vault, initial_note=note)
    async with app.run_test(size=(110, 34)) as pilot:
        editor = app.editor()
        assert editor.vim is not None and editor.vim.mode == "NORMAL"
        await type_keys(pilot, "ddix<esc>")
        assert editor.text == "xsecond"
        # A new note is empty, so it is ready to type in.
        await pilot.press("ctrl+n")
        await pilot.pause()
        assert app.editor().vim.mode == "INSERT"
        await type_keys(pilot, "hello")
        assert app.editor().text == "hello"
    assert Settings().vim_keys is False


async def test_vim_keys_are_off_by_default_and_the_outliner_never_has_them(tmp_path):
    app = Jotline(Vault(tmp_path))
    async with app.run_test(size=(110, 34)) as pilot:
        editor = app.editor()
        assert editor.vim is None
        await pilot.press(*"dd")
        assert editor.text == "dd"
        assert vim.Vim is not None
