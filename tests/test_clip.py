"""Clipping a web page: the converter, the fetch rules, and the two ways to ask for one.

Every request here goes to a server started on 127.0.0.1 by the test.
"""
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import subprocess
import sys
import threading

import pytest

from jotline import clip
from jotline.app import Jotline
from jotline.clip import ClipError, Page, checked_address, fetch_page, html_to_markdown, note_body
from jotline.store import Vault

ARTICLE = """<!doctype html><html><head><meta charset="utf-8"><title>How to brew #1 coffee | Example</title>
<style>p{color:red}</style><script>alert(1)</script></head>
<body><nav><a href="/">Home</a></nav><header><h1>Site name</h1></header>
<main><article><h1>How to <em>brew</em> coffee</h1>
<p>By <a href="/authors/sam">Sam</a>.   This is the
 <strong> first </strong>paragraph with <code>grind --fine</code>, a [[Fake link]], a #hashtag and 2 * 3 * 4.</p>
<p>1. Not a list<br>- nor this<br># nor a heading</p>
<h2>Steps</h2>
<ol><li>Boil water</li><li>Grind beans<ul><li>Medium</li><li><p>Fine</p><p>second</p></li></ul></li><li>[ ] Pour</li></ol>
<blockquote><p>Quoted</p></blockquote>
<pre><code>brew --temp 93 &lt;beans&gt;
  a ``` fence</code></pre>
<table><tr><th>Bean</th><th>Roast</th></tr><tr><td>Kenya</td><td>Light | bright</td></tr></table>
<p><img src="/img/cup.png" alt="A cup"><img src="x.png"> <a href="javascript:alert(1)">bad</a>
<a href="https://example.org/a(b)">paren</a></p>
<hr><p hidden>secret</p><aside>Related junk</aside>
<p>Enough text for this to count as the article, so the main region is chosen over the rest of the page here.</p>
</article></main><footer>© Example</footer></body></html>"""

EXPECTED = """# How to *brew* coffee

By [Sam](https://example.com/authors/sam). This is the **first** paragraph with `grind --fine`, a \\[\\[Fake link]], a \\#hashtag and 2 \\* 3 \\* 4.

1\\. Not a list
\\- nor this
\\# nor a heading

## Steps

1. Boil water
2. Grind beans
   - Medium
   - Fine
     second
3. \\[ ] Pour

> Quoted

````
brew --temp 93 <beans>
  a ``` fence
````

| Bean | Roast |
| --- | --- |
| Kenya | Light \\| bright |

![A cup](https://example.com/img/cup.png) bad [paren](<https://example.org/a(b)>)

---

Enough text for this to count as the article, so the main region is chosen over the rest of the page here."""


def test_a_page_becomes_readable_markdown_and_nothing_else():
    title, markdown = html_to_markdown(ARTICLE, 'https://example.com/blog/coffee')
    assert title == 'How to brew #1 coffee | Example'
    assert markdown == EXPECTED


def test_a_clipped_page_cannot_tag_link_or_add_tasks(tmp_path):
    vault = Vault(tmp_path)
    _, markdown = html_to_markdown(ARTICLE, 'https://example.com/blog/coffee')
    note = vault.new(note_body(Page('https://example.com/blog/coffee', 'How to brew #1 coffee [[x]]', markdown),
                               today=date(2026, 12, 14)))
    assert note.tags == set()
    assert note.links == set()
    from jotline.tasks import note_tasks
    assert note_tasks(note) == []
    assert note.body.startswith('# How to brew \\#1 coffee \\[\\[x]]\n\nSource: <https://example.com/blog/coffee>\n'
                                'Clipped: 2026-12-14\n\n# How to')


def test_a_backslash_keeps_a_hash_from_being_a_tag(tmp_path):
    note = Vault(tmp_path).new('Ranked \\#1 in #coffee, C# and \\\\#odd')
    assert note.tags == {'coffee'}


def test_a_comment_sits_between_the_source_and_the_text():
    body = note_body(Page('https://example.com/', 'T', 'Text'), '  for the trip  ', today=date(2026, 12, 14))
    assert body == '# T\n\nSource: <https://example.com/>\nClipped: 2026-12-14\n\nfor the trip\n\nText\n'


def test_pages_without_a_main_region_keep_the_body_and_fall_back_for_the_title():
    title, markdown = html_to_markdown('<body><h1>Only C# heading</h1><p>Short.</p><li>stray item</li></body>')
    assert title == 'Only C# heading'
    assert markdown == '# Only C# heading\n\nShort.\n\n- stray item'
    assert html_to_markdown('<main>tiny</main><p>The rest of the page.</p>')[1] == 'tiny\n\nThe rest of the page.'


def test_broken_and_hostile_markup_is_survived():
    assert html_to_markdown('<p>open <b>bold <i>both</p><p>next</b>')[1] == 'open **bold *both***\n\nnext'
    assert html_to_markdown('</div></p>stray ends<br>stay text')[1] == 'stray ends\nstay text'
    assert html_to_markdown('<div>' * 5000 + 'deep' + '</div>' * 5000)[1] == ''
    assert html_to_markdown('a\x1b[31mb\x07c<svg><title>icon</title></svg>')[1] == 'a\\[31mbc'
    assert html_to_markdown('<a href="file:///etc/passwd">x</a> <a href="//cdn.example/y">y</a>',
                            'https://example.com/')[1] == 'x [y](https://cdn.example/y)'


@pytest.mark.parametrize('address, checked', [
    ('https://example.com/a', 'https://example.com/a'),
    ('  example.com/a ', 'https://example.com/a'),
    ('http://localhost:8000/', 'http://localhost:8000/'),
])
def test_addresses_that_are_accepted(address, checked):
    assert checked_address(address) == checked


@pytest.mark.parametrize('address', ['', 'file:///etc/passwd', 'ftp://example.com/x', 'javascript:alert(1)',
                                     'mailto:a@example.com', 'https://', 'https://exa mple.com', 'data:text/html,x'])
def test_addresses_that_are_refused(address):
    with pytest.raises(ClipError, match='http:// or https://'):
        checked_address(address)


class Site(BaseHTTPRequestHandler):
    seen: list = []

    def do_GET(self):
        Site.seen.append((self.path, dict(self.headers)))
        if self.path == '/article':
            self.reply(200, 'text/html; charset=utf-8', ARTICLE.encode())
        elif self.path == '/moved':
            self.send_response(302)
            self.send_header('Location', '/article')
            self.end_headers()
        elif self.path == '/away':
            self.send_response(302)
            self.send_header('Location', 'file:///etc/passwd')
            self.end_headers()
        elif self.path == '/latin':
            self.reply(200, 'text/html', '<meta charset="iso-8859-1"><p>caf\xe9 au lait</p>'.encode('latin-1'))
        elif self.path == '/plain':
            self.reply(200, 'text/plain; charset=utf-8', b'# not a heading\r\n#tag and [[link]]\r\n- [ ] no task\r\n')
        elif self.path == '/pdf':
            self.reply(200, 'application/pdf', b'%PDF-1.7')
        elif self.path == '/empty':
            self.reply(200, 'text/html', b'<html><body><script>render()</script></body></html>')
        elif self.path == '/huge':
            self.reply(200, 'text/html', b'<p>' + b'x' * (clip.FETCH_LIMIT_BYTES + 10))
        else:
            self.reply(404, 'text/html', b'<p>nope</p>')

    def reply(self, status, kind, body):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def site(monkeypatch):
    # A proxy configured on the machine running the tests must not be asked for 127.0.0.1.
    monkeypatch.setenv('NO_PROXY', '127.0.0.1')
    monkeypatch.setenv('no_proxy', '127.0.0.1')
    Site.seen = []
    server = ThreadingHTTPServer(('127.0.0.1', 0), Site)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_address[1]}'
    server.shutdown()
    server.server_close()


def test_fetch_follows_a_redirect_and_reports_the_final_address(site):
    page = fetch_page(site + '/moved')
    assert page.url == site + '/article'
    assert page.title == 'How to brew #1 coffee | Example'
    assert '[Sam](' + site + '/authors/sam)' in page.markdown
    path, headers = Site.seen[0]
    assert headers['User-Agent'].startswith('jotline/')
    assert 'Cookie' not in headers and 'Referer' not in headers


def test_fetch_reads_the_declared_charset_and_plain_text(site):
    assert fetch_page(site + '/latin').markdown == 'café au lait'
    plain = fetch_page(site + '/plain')
    assert plain.markdown == '\\# not a heading\n\\#tag and \\[\\[link]]\n\\- \\[ ] no task'
    assert plain.title == '127.0.0.1'


@pytest.mark.parametrize('path, message', [
    ('/missing', 'answered 404'),
    ('/pdf', 'sent application/pdf, not a web page'),
    ('/empty', 'no readable text'),
    ('/huge', 'larger than 5 MB'),
    ('/away', 'redirects to something that is not a web page'),
])
def test_fetch_failures_say_what_happened(site, path, message):
    with pytest.raises(ClipError, match=message):
        fetch_page(site + path)


def test_an_unreachable_host_is_reported(monkeypatch):
    monkeypatch.setenv('NO_PROXY', '127.0.0.1')
    monkeypatch.setenv('no_proxy', '127.0.0.1')
    with pytest.raises(ClipError, match='Could not reach 127.0.0.1'):
        fetch_page('http://127.0.0.1:9/', timeout=2)


def run_cli(vault, *args):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path), NO_PROXY='127.0.0.1', no_proxy='127.0.0.1')
    return subprocess.run([sys.executable, '-m', 'jotline', '--vault', str(vault), *args],
                          capture_output=True, timeout=30, env=env, stdin=subprocess.DEVNULL)


def test_capture_url_saves_one_inbox_note_with_the_comment(site, tmp_path):
    result = run_cli(tmp_path, 'capture', '--url', site + '/article', 'for', 'Saturday')
    assert result.returncode == 0, result.stderr
    vault = Vault(tmp_path)
    [note] = vault.notes()
    assert result.stdout.decode().strip() == note.id
    assert note.collection == 'inbox'
    assert note.title == 'How to brew \\#1 coffee | Example'
    assert f'Source: <{site}/article>' in note.body and '\n\nfor Saturday\n\n# How to *brew* coffee' in note.body
    assert note.tags == set()


def test_capture_url_failures_save_nothing(site, tmp_path):
    result = run_cli(tmp_path, 'capture', '--url', site + '/missing')
    assert result.returncode != 0
    assert 'answered 404' in result.stderr.decode()
    assert list(tmp_path.glob('*.md')) == []
    result = run_cli(tmp_path, 'capture', '--url', site + '/article', '--daily')
    assert result.returncode != 0 and 'cannot be combined with --daily' in result.stderr.decode()
    assert Site.seen == [('/missing', Site.seen[0][1])]


def test_an_ordinary_capture_does_not_load_the_clipper(tmp_path):
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path))
    code = ("import sys; from jotline import cli; sys.argv = ['jotline', '--vault', sys.argv[1], 'capture', 'hi'];"
            "cli.main(); assert 'jotline.clip' not in sys.modules and 'html.parser' not in sys.modules")
    result = subprocess.run([sys.executable, '-c', code, str(tmp_path)], capture_output=True, timeout=30, env=env)
    assert result.returncode == 0, result.stderr


async def test_the_app_command_fetches_off_the_ui_thread_and_files_the_note(site, tmp_path):
    vault = Vault(tmp_path)
    app = Jotline(vault)
    async with app.run_test(size=(110, 34)) as pilot:
        await pilot.press(*'draft')
        app.command('clip')
        await pilot.pause()
        await pilot.press(*(site + '/article'), 'enter')
        await app.workers.wait_for_complete()
        await pilot.pause()
        [note] = [note for note in vault.notes() if note.body != 'draft']
        assert note.title == 'How to brew \\#1 coffee | Example'
        # The note being written is still the one on screen.
        assert app.editor().text == 'draft'
        assert app.current.id != note.id


async def test_the_app_reports_a_failed_fetch_and_a_bad_address(site, tmp_path, monkeypatch):
    app = Jotline(Vault(tmp_path))
    shown = []
    async with app.run_test(size=(110, 34)) as pilot:
        monkeypatch.setattr(app, 'notify', lambda message, **options: shown.append(message))
        app.clip_address('file:///etc/passwd')
        assert 'http:// or https://' in shown[-1]
        assert not app.workers
        app.clip_address(site + '/missing')
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert 'answered 404' in shown[-1]
        assert list(tmp_path.glob('*.md')) == []
