"""Attachments: files copied into the vault, linked from notes, and carried by backups and exports."""
import json
import os
import subprocess
import sys
import zipfile

import pytest
from textual import events

from jotline import attachments
from jotline.app import Jotline
from jotline.attachments import (AttachmentError, attach_file, clipboard_image, clipboard_image_commands,
                                 linked_names, listed, markdown_link, pasted_path, read_attachment, store_bytes,
                                 stored_name, usage)
from jotline.backup_restore import preview_backup, restore_backup
from jotline.cli_doctor import doctor_report
from jotline.export import carry_attachments, export_bytes, image_embedder
from jotline.modal import Palette, TextPrompt
from jotline.settings import Settings
from jotline.store import Vault

PNG = b'\x89PNG\r\n\x1a\n' + bytes(range(256))


def run_cli(vault, *args):
    environment = dict(os.environ, PYTHONPATH='src', NO_COLOR='1')
    return subprocess.run([sys.executable, '-m', 'jotline', '--vault', str(vault), *args],
                          capture_output=True, text=True, env=environment, timeout=60)


@pytest.fixture
def picture(tmp_path):
    path = tmp_path / 'outside' / 'Team Photo (2).PNG'
    path.parent.mkdir()
    path.write_bytes(PNG)
    return path


def test_a_stored_name_is_plain_and_carries_the_content_hash():
    assert stored_name('Team Photo (2).PNG', 'a4faa983b5ffff') == 'Team-Photo-2-a4faa983b5.png'
    assert stored_name('../../etc/passwd', '0123456789ab') == 'passwd-0123456789.'.rstrip('.')
    assert stored_name('résumé.final.PDF', '0123456789ab') == 'resume-final-0123456789.pdf'
    assert stored_name('日本語.png', '0123456789ab') == 'file-0123456789.png'
    assert stored_name('archive.tar.gz', '0123456789ab') == 'archive-tar-0123456789.gz'
    assert stored_name('weird.' + 'x' * 30, '0123456789ab').endswith('-0123456789')
    assert attachments.NAME.fullmatch(stored_name('-..--', '0123456789ab'))


def test_attaching_copies_the_file_once_and_leaves_the_original(tmp_path, picture):
    vault = Vault(tmp_path / 'vault')
    first = attach_file(vault, picture)
    again = attach_file(vault, picture)
    assert first == again
    assert first.is_image and first.relative == f'attachments/{first.name}'
    assert picture.read_bytes() == PNG
    stored = vault.path / 'attachments' / first.name
    assert stored.read_bytes() == PNG
    assert stored.stat().st_mode & 0o777 == 0o600
    assert (vault.path / 'attachments').stat().st_mode & 0o777 == 0o700
    assert listed(vault) == [first]
    # Nothing is left behind from the write, and the vault does not read the folder as notes.
    assert [path.name for path in (vault.path / 'attachments').iterdir()] == [first.name]
    assert vault.notes() == []


def test_two_files_with_one_name_keep_separate_copies(tmp_path):
    vault = Vault(tmp_path / 'vault')
    one = store_bytes(vault, b'first', 'notes.txt')
    two = store_bytes(vault, b'second', 'notes.txt')
    assert one.name != two.name
    assert read_attachment(vault, one.name) == b'first'
    assert read_attachment(vault, two.name) == b'second'


def test_a_file_already_in_the_attachments_folder_is_linked_not_copied(tmp_path, picture):
    vault = Vault(tmp_path / 'vault')
    first = attach_file(vault, picture)
    assert attach_file(vault, vault.path / 'attachments' / first.name) == first
    assert len(listed(vault)) == 1


def test_what_cannot_be_attached_says_why_and_stores_nothing(tmp_path):
    vault = Vault(tmp_path / 'vault')
    (tmp_path / 'empty.txt').write_bytes(b'')
    for source, reason in ((tmp_path / 'missing.png', 'Could not read'), (tmp_path, 'is a folder'),
                           (tmp_path / 'empty.txt', 'is empty')):
        with pytest.raises(AttachmentError, match=reason):
            attach_file(vault, source)
    with pytest.raises(AttachmentError, match='at most'):
        store_bytes(vault, b'x' * (attachments.MAX_ATTACHMENT_BYTES + 1), 'big.bin')
    assert not (vault.path / 'attachments').exists()


def test_a_large_source_is_refused_before_it_is_read(tmp_path, monkeypatch):
    vault = Vault(tmp_path / 'vault')
    monkeypatch.setattr(attachments, 'MAX_ATTACHMENT_BYTES', 10)
    (tmp_path / 'big.bin').write_bytes(b'x' * 11)
    with pytest.raises(AttachmentError, match='big.bin is 11 B'):
        attach_file(vault, tmp_path / 'big.bin')


def test_a_symlink_in_place_of_the_folder_is_refused(tmp_path, picture):
    vault = Vault(tmp_path / 'vault')
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    (vault.path / 'attachments').symlink_to(elsewhere)
    with pytest.raises(AttachmentError, match='not a plain folder'):
        attach_file(vault, picture)
    assert list(elsewhere.iterdir()) == []
    assert listed(vault) == []


def test_links_are_plain_markdown_and_are_found_again(tmp_path, picture):
    vault = Vault(tmp_path / 'vault')
    image = attach_file(vault, picture)
    document = store_bytes(vault, b'%PDF', 'Q3 [draft] report.pdf')
    assert markdown_link(image, picture.name) == f'![Team Photo (2).PNG](attachments/{image.name})'
    assert markdown_link(document, 'Q3 [draft] report.pdf') == f'[Q3  draft  report.pdf](attachments/{document.name})'
    body = (f'See {markdown_link(image, "a")} and {markdown_link(document, "b")}, twice: '
            f'{markdown_link(image, "a")}\n[web](https://example.org/attachments/x.png) '
            '[up](attachments/../secret.md) [sub](attachments/a/b.png)')
    assert linked_names(body) == [image.name, document.name]


def test_usage_lists_the_notes_that_link_each_file(tmp_path, picture):
    vault = Vault(tmp_path / 'vault')
    image = attach_file(vault, picture)
    spare = store_bytes(vault, b'spare', 'spare.txt')
    note = vault.new(f'# Trip\n\n{markdown_link(image)}\n')
    vault.save(note)
    used = usage(vault.notes())
    assert [linked.id for linked in used[image.name]] == [note.id]
    assert spare.name not in used


def test_a_pasted_path_is_recognised_in_every_form_a_terminal_sends(picture, tmp_path):
    plain = str(picture)
    assert pasted_path(plain) == picture
    assert pasted_path(f"'{plain}'\n") == picture
    assert pasted_path(f'"{plain}"') == picture
    assert pasted_path(plain.replace(' ', '\\ ').replace('(', '\\(').replace(')', '\\)')) == picture
    assert pasted_path('file://' + plain.replace(' ', '%20')) == picture
    for text in ('', 'just some words', 'relative/path.png', str(tmp_path / 'missing.png'), str(tmp_path),
                 f'{plain}\n{plain}', 'file://elsewhere.example' + plain, 'https://example.org/a.png'):
        assert pasted_path(text) is None


def test_the_cli_attaches_files_and_lists_them(tmp_path, picture):
    vault = tmp_path / 'vault'
    note_id = run_cli(vault, 'capture', 'Trip notes').stdout.strip()
    report = tmp_path / 'report.pdf'
    report.write_bytes(b'%PDF-1.7')
    attached = run_cli(vault, 'attach', note_id, str(picture), str(report), '--json')
    assert attached.returncode == 0, attached.stderr
    record = json.loads(attached.stdout)
    names = [item['name'] for item in record['attachments']]
    assert record['id'] == note_id and [item['image'] for item in record['attachments']] == [True, False]
    body = run_cli(vault, 'export', note_id).stdout
    assert body == (f'Trip notes\n![Team Photo (2).PNG](attachments/{names[0]})\n'
                    f'[report.pdf](attachments/{names[1]})\n')

    listing = run_cli(vault, 'attachments')
    assert listing.stdout.splitlines() == [f'attachments/{names[1]}\t8 B\t1 note',
                                           f'attachments/{names[0]}\t264 B\t1 note']
    assert run_cli(vault, 'attachments', '--unused').stdout == ''
    as_json = json.loads(run_cli(vault, 'attachments', '--json').stdout)
    assert [item['notes'] for item in as_json] == [[note_id], [note_id]]


def test_the_cli_leaves_the_note_alone_when_a_file_is_missing(tmp_path, picture):
    vault = tmp_path / 'vault'
    note_id = run_cli(vault, 'capture', 'Trip notes').stdout.strip()
    failed = run_cli(vault, 'attach', note_id, str(picture), str(tmp_path / 'missing.pdf'))
    assert failed.returncode != 0
    assert 'missing.pdf' in failed.stderr and 'Nothing was attached' in failed.stderr
    assert run_cli(vault, 'export', note_id).stdout == 'Trip notes\n'
    # The first file was copied before the second failed, and shows up as unused.
    assert run_cli(vault, 'attachments', '--unused').stdout.count('unused') == 1
    assert run_cli(tmp_path / 'no-vault', 'attachments', '--json').stdout.strip() == '[]'
    assert not (tmp_path / 'no-vault').exists()


def test_backups_carry_attachments_and_a_restore_brings_them_back(tmp_path, picture):
    vault = Vault(tmp_path / 'vault')
    image = attach_file(vault, picture)
    note = vault.new(f'# Trip\n\n{markdown_link(image)}\n')
    vault.save(note)
    (vault.path / 'attachments' / 'not a jotline name!.txt').write_text('left out')
    archive = vault.backup()
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        assert f'attachments/{image.name}' in names
        assert not any('not a jotline name' in name for name in names)
        assert bundle.read(f'attachments/{image.name}') == PNG
        assert 'attachments' in json.loads(bundle.read('jotline-backup-manifest.json'))['scope']
    preview = preview_backup(archive)
    assert preview.attachments == 1 and 'Attachments: 1' in preview.describe()
    restored = restore_backup(preview, tmp_path / 'restored', vault.path)
    assert (restored / 'attachments' / image.name).read_bytes() == PNG
    assert Vault(restored).read(note.id).body == note.body


def test_a_backup_with_a_strange_attachment_entry_is_refused(tmp_path):
    for name in ('attachments/../evil.png', 'attachments/sub/a.png', 'attachments/.hidden', 'other/a.png'):
        archive = tmp_path / 'bad.zip'
        with zipfile.ZipFile(archive, 'w') as bundle:
            bundle.writestr('jotline-backup-manifest.json', json.dumps({'created': 'now', 'scope': 's', 'skipped': []}))
            bundle.writestr(name, b'x')
        with pytest.raises(ValueError):
            preview_backup(archive)


def test_backups_skip_attachments_before_notes_when_the_budget_runs_out(tmp_path, monkeypatch):
    from jotline import history
    vault = Vault(tmp_path / 'vault')
    note = vault.new('# Kept\n')
    vault.save(note)
    store_bytes(vault, b'a' * 600, 'a.bin')
    store_bytes(vault, b'b' * 600, 'b.bin')
    monkeypatch.setattr(history, 'MAX_BACKUP_BYTES', 1000)
    archive = vault.backup()
    with zipfile.ZipFile(archive) as bundle:
        names = bundle.namelist()
        skipped = json.loads(bundle.read('jotline-backup-manifest.json'))['skipped']
    assert sum(name.endswith('.md') for name in names) == 1
    assert sum(name.startswith('attachments/') for name in names) == 1
    assert [entry['reason'] for entry in skipped] == ['backup byte budget reached']
    assert 'skipped 1' in vault.backup_warning


def test_html_export_holds_attached_images_and_markdown_export_brings_the_files(tmp_path, picture):
    vault = Vault(tmp_path / 'vault')
    image = attach_file(vault, picture)
    document = store_bytes(vault, b'%PDF', 'report.pdf')
    body = (f'# Trip\n\n{markdown_link(image, "The team")}\n\n{markdown_link(document, "report.pdf")}\n\n'
            '![remote](https://example.org/x.png) ![gone](attachments/gone-0000000000.png)\n')

    page = export_bytes('Trip', body, 'html', {}, image_embedder(vault)).decode()
    assert '<img src="data:image/png;base64,' in page and 'alt="The team"' in page
    assert "img-src data:" in page
    # Anything that is not an attached image stays a link; nothing is fetched or read from elsewhere.
    assert '<a href="https://example.org/x.png">remote</a>' in page
    assert '<a href="attachments/gone-0000000000.png">gone</a>' in page
    assert f'<a href="attachments/{document.name}">report.pdf</a>' in page
    assert 'img-src' not in export_bytes('Trip', body, 'html', {}).decode()
    assert 'img-src' not in export_bytes('Plain', '# Plain\n', 'html', {}, image_embedder(vault)).decode()

    out = tmp_path / 'out'
    out.mkdir()
    said = carry_attachments(vault, body, 'markdown', out / 'trip.md')
    assert said.startswith('2 attachments in ') and '1 could not be copied (gone-0000000000.png)' in said
    assert (out / 'attachments' / image.name).read_bytes() == PNG
    # A second export finds them there; a different file under the same name is not replaced.
    assert carry_attachments(vault, body, 'markdown', out / 'again.md').startswith('2 attachments in ')
    (out / 'attachments' / document.name).write_bytes(b'something else entirely')
    assert '2 could not be copied' in carry_attachments(vault, body, 'markdown', out / 'third.md')
    assert (out / 'attachments' / document.name).read_bytes() == b'something else entirely'

    web = tmp_path / 'web'
    web.mkdir()
    assert carry_attachments(vault, body, 'html', web / 'trip.html').startswith('1 attachment in ')
    assert [path.name for path in (web / 'attachments').iterdir()] == [document.name]
    assert 'not included in PDF' in carry_attachments(vault, body, 'pdf', web / 'trip.pdf')
    assert carry_attachments(vault, '# No files\n', 'markdown', web / 'none.md') == ''


def test_the_embedded_images_stop_at_the_page_budget(tmp_path, monkeypatch):
    from jotline import export
    vault = Vault(tmp_path / 'vault')
    one = store_bytes(vault, PNG, 'one.png')
    two = store_bytes(vault, PNG + b'more', 'two.png')
    monkeypatch.setattr(export, 'EMBED_LIMIT_BYTES', len(PNG) + 10)
    page = export_bytes('T', f'{markdown_link(one)} {markdown_link(two)}\n', 'html', {}, image_embedder(vault)).decode()
    assert page.count('<img ') == 1 and f'<a href="attachments/{two.name}">' in page


def test_cli_export_to_a_file_says_where_the_attachments_went(tmp_path, picture):
    vault = tmp_path / 'vault'
    note_id = run_cli(vault, 'capture', 'Trip notes').stdout.strip()
    run_cli(vault, 'attach', note_id, str(picture))
    out = tmp_path / 'out'
    out.mkdir()
    exported = run_cli(vault, 'export', note_id, '-o', str(out / 'trip.md'))
    assert exported.stdout.strip() == str(out / 'trip.md')
    assert '1 attachment in' in exported.stderr
    assert len(list((out / 'attachments').iterdir())) == 1
    html = run_cli(vault, 'export', note_id, '--format', 'html')
    assert 'data:image/png;base64,' in html.stdout


def test_doctor_counts_attachments_and_warns_about_a_missing_one(tmp_path, picture):
    vault = Vault(tmp_path / 'vault')
    image = attach_file(vault, picture)
    store_bytes(vault, b'spare', 'spare.txt')
    note = vault.new(f'# Trip\n\n{markdown_link(image)}\n')
    vault.save(note)
    state = doctor_report(vault, '')['ancillary']['attachments']
    assert (state['count'], state['bytes'], state['unused'], state['missing']) == (2, len(PNG) + 5, 1, [])
    assert not [warning for warning in doctor_report(vault, '')['warnings'] if 'attachments' in warning]
    (vault.path / 'attachments' / image.name).unlink()
    report = doctor_report(vault, '')
    assert report['ancillary']['attachments']['missing'] == [image.name]
    assert any(image.name in warning and 'Trip' in warning for warning in report['warnings'])


def test_clipboard_image_tools_are_chosen_for_the_platform(monkeypatch):
    monkeypatch.setattr(attachments.shutil, 'which', lambda name: f'/usr/bin/{name}')
    monkeypatch.setenv('WAYLAND_DISPLAY', 'wayland-0')
    assert [command[0] for command in clipboard_image_commands('linux')] == ['/usr/bin/wl-paste', '/usr/bin/xclip']
    monkeypatch.delenv('WAYLAND_DISPLAY')
    assert [command[0] for command in clipboard_image_commands('linux')] == ['/usr/bin/xclip', '/usr/bin/wl-paste']
    assert [command[0] for command in clipboard_image_commands('darwin')] == ['/usr/bin/pngpaste',
                                                                             '/usr/bin/osascript']
    monkeypatch.setattr(attachments.shutil, 'which', lambda name: None)
    assert clipboard_image_commands('linux') == []
    with pytest.raises(AttachmentError, match='needs'):
        clipboard_image()


def test_clipboard_image_reads_png_and_the_applescript_form(monkeypatch):
    replies = iter([subprocess.CompletedProcess([], 1, b'', b'no image'),
                    subprocess.CompletedProcess([], 0, PNG, b'')])
    monkeypatch.setattr(attachments, 'clipboard_image_commands', lambda: [['first'], ['second']])
    monkeypatch.setattr(attachments.subprocess, 'run', lambda *args, **options: next(replies))
    assert clipboard_image() == PNG
    encoded = '«data PNGf'.encode() + PNG.hex().upper().encode() + '»\n'.encode()
    monkeypatch.setattr(attachments.subprocess, 'run',
                        lambda *args, **options: subprocess.CompletedProcess([], 0, encoded, b''))
    assert clipboard_image() == PNG
    monkeypatch.setattr(attachments.subprocess, 'run',
                        lambda *args, **options: subprocess.CompletedProcess([], 0, b'plain text', b''))
    with pytest.raises(AttachmentError, match='no image'):
        clipboard_image()


async def test_the_app_attaches_a_file_and_links_it_at_the_cursor(tmp_path, picture):
    vault = Vault(tmp_path / 'vault')
    app = Jotline(vault)
    async with app.run_test(size=(110, 34)) as pilot:
        await pilot.press(*'See ')
        app.command('attach')
        await pilot.pause()
        assert isinstance(app.screen, TextPrompt)
        app.screen.query_one('#prompt-value').value = f"'{picture}'"
        await pilot.press('enter')
        await pilot.pause()
        [stored] = listed(vault)
        assert app.editor().text == f'See ![Team Photo (2).PNG](attachments/{stored.name})'
        # One undo takes the link out again; the copy stays for the backup to find.
        await pilot.press('ctrl+z')
        assert app.editor().text == 'See '

        app.command('attach')
        await pilot.pause()
        app.screen.query_one('#prompt-value').value = str(tmp_path / 'missing.png')
        await pilot.press('enter')
        await pilot.pause()
        assert app.editor().text == 'See '


async def test_pasting_an_image_path_attaches_it_and_other_pastes_are_text(tmp_path, picture):
    vault = Vault(tmp_path / 'vault')
    app = Jotline(vault)
    text_file = tmp_path / 'outside' / 'notes.txt'
    text_file.write_text('hello')
    async with app.run_test(size=(110, 34)) as pilot:
        editor = app.editor()
        editor.post_message(events.Paste(str(picture)))
        await pilot.pause()
        [stored] = listed(vault)
        assert editor.text == f'![Team Photo (2).PNG](attachments/{stored.name})'

        editor.post_message(events.Paste(f' {text_file} and words'))
        editor.post_message(events.Paste(f' {text_file}'))
        await pilot.pause()
        assert editor.text.endswith(f' {text_file} and words {text_file}')
        assert listed(vault) == [stored]

        app.settings.attach_pasted_images = False
        editor.post_message(events.Paste(str(picture)))
        await pilot.pause()
        assert editor.text.endswith(str(picture))
        assert listed(vault) == [stored]


async def test_the_app_lists_a_notes_attachments_and_opens_one(tmp_path, picture, monkeypatch):
    vault = Vault(tmp_path / 'vault')
    image = attach_file(vault, picture)
    note = vault.new(f'# Trip\n\n{markdown_link(image)} [gone](attachments/gone-0000000000.pdf)\n')
    vault.save(note)
    app = Jotline(vault, initial_note=note)
    started = []
    monkeypatch.setattr(attachments, 'opener_command', lambda: ['open-it'])
    monkeypatch.setattr(attachments.subprocess, 'Popen', lambda command, **options: started.append(command))
    shown = []
    async with app.run_test(size=(110, 34)) as pilot:
        app.command('attachments')
        await pilot.pause()
        assert isinstance(app.screen, Palette)
        assert [label for _, label in app.screen.choices] == [f'{image.name} · 264 B',
                                                              'gone-0000000000.pdf · missing from the vault']
        await pilot.press('enter')
        await pilot.pause()
        assert started == [['open-it', str(vault.path / 'attachments' / image.name)]]
        monkeypatch.setattr(app, 'notify', lambda message, **options: shown.append(message))
        app.open_attachment_named('gone-0000000000.pdf')
        assert 'missing from the vault' in shown[-1]


async def test_the_clipboard_image_command_stores_and_links_the_image(tmp_path, monkeypatch):
    vault = Vault(tmp_path / 'vault')
    app = Jotline(vault)
    monkeypatch.setattr(attachments, 'clipboard_image', lambda: PNG)
    async with app.run_test(size=(110, 34)) as pilot:
        app.command('attach-clipboard')
        await pilot.pause()
        [stored] = listed(vault)
        assert stored.name.startswith('Pasted-image-') and stored.name.endswith('.png')
        assert app.editor().text.startswith('![Pasted image ') and f'(attachments/{stored.name})' in app.editor().text


def test_the_paste_setting_is_a_saved_preference(tmp_path):
    settings = Settings()
    assert settings.attach_pasted_images is True
    settings.attach_pasted_images = False
    settings.save(tmp_path / 'settings.json')
    loaded, warning = Settings.load(tmp_path / 'settings.json')
    assert loaded.attach_pasted_images is False and not warning
