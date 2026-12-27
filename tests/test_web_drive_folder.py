"""Choosing the Google Drive folder that PikPak files are sent to."""
import io
import json
import subprocess
import time
from types import SimpleNamespace

import pytest

from uav_downloader.web import converter, pikpak, routes_files
from uav_downloader.web.cloud_index import CloudIndex


@pytest.fixture(autouse=True)
def drive(monkeypatch):
    monkeypatch.setattr(converter, 'gdrive_available', lambda **_k: True)
    monkeypatch.setattr(converter, 'gdrive_remote', lambda: 'gdrive')
    monkeypatch.setattr(converter, 'rclone_bin', lambda: 'rclone')
    monkeypatch.setattr(converter, 'default_cloud_folder', lambda kind='gdrive': 'converted')


def _until(check, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(.01)
    return False


# --- listing ---------------------------------------------------------------------------------

def _row(name):
    return {'name': name, 'id': f'id-{name}', 'modified': '2026-01-02'}


def _rclone(monkeypatch, names=(), code=0, err=b''):
    calls = []

    def run(argv, **_kw):
        calls.append(argv)
        return SimpleNamespace(returncode=code, stdout=json.dumps([{'Name': n, 'IsDir': True, 'ID': f'id-{n}', 'ModTime': '2026-01-02T03:04:05Z'} for n in names]).encode(), stderr=err)
    monkeypatch.setattr(converter.subprocess, 'run', run)
    return calls


@pytest.mark.parametrize('path, remote, parts', [
    ('', 'gdrive:converted', ['converted']),
    ('/', 'gdrive:', []),
    ('/Movies/Q&A: 2024 ', 'gdrive:Movies/Q&A: 2024 ', ['Movies', 'Q&A: 2024 ']),
    ('หนัง/ดู　แล้ว', 'gdrive:หนัง/ดู　แล้ว', ['หนัง', 'ดู　แล้ว']),
])
def test_lists_the_folders_of_the_right_place(monkeypatch, path, remote, parts):
    calls = _rclone(monkeypatch, ['b', 'A', 'ค: ง'])
    assert converter.list_drive_folders(path) == {'parts': parts, 'folders': [_row('A'), _row('b'), _row('ค: ง')], 'exists': True}
    assert calls[0][1:3] == ['lsjson', remote] and '--dirs-only' in calls[0]


def test_a_folder_that_is_not_there_yet_is_not_an_error(monkeypatch):
    _rclone(monkeypatch, code=3, err=b'ERROR : error listing: directory not found')
    assert converter.list_drive_folders('New one') == {'parts': ['New one'], 'folders': [], 'exists': False}


def test_other_failures_are_reported_without_rclone_output(monkeypatch):
    _rclone(monkeypatch, code=1, err=b'token=secret expired')
    with pytest.raises(ValueError, match='Could not read the Google Drive folders') as err:
        converter.list_drive_folders('x')
    assert 'secret' not in str(err.value)

    def slow(argv, **_kw):
        raise subprocess.TimeoutExpired(argv, 60)
    monkeypatch.setattr(converter.subprocess, 'run', slow)
    with pytest.raises(ValueError, match='did not answer in time'):
        converter.list_drive_folders('x')


@pytest.mark.parametrize('path', ['..', 'a/../b', 'a/./b', ' .. /x', 'a\nb', 'x' * 256])
def test_unsafe_folders_are_refused(path):
    with pytest.raises(ValueError, match='Invalid Google Drive folder'):
        converter.drive_parts(path)


def test_route(monkeypatch):
    _rclone(monkeypatch, ['A'])
    sent = []
    req = SimpleNamespace(_send=lambda *a: sent.append(a))
    route = routes_files.POST_ROUTES['/api/gdrive/folders']
    route(req, {}, None)
    assert sent == [(200, {'parts': ['converted'], 'folders': [_row('A')], 'exists': True})]
    for bad in ({'path': 1}, {'path': None}, {'x': 'y'}):
        with pytest.raises(ValueError):
            route(req, bad, None)


# --- sending ---------------------------------------------------------------------------------

@pytest.fixture
def pull(tmp_path, monkeypatch):
    calls, out = [], {'text': 'Transferred: 100%\n', 'code': 0}

    class Proc:
        def __init__(self, argv, **_kw):
            calls.append(argv)
            self.stderr, self.returncode = io.StringIO(out['text']), None

        def wait(self, timeout=None):
            self.returncode = out['code']
    monkeypatch.setattr(pikpak, 'get_info', lambda fid: {'id': fid, 'name': fid, 'kind': 'file', 'size': 9, 'mime': ''})
    monkeypatch.setattr(pikpak, 'run_cli', lambda *a, **k: 'https://dl.example/x\n')
    monkeypatch.setattr(pikpak.subprocess, 'Popen', Proc)
    runner = pikpak.PikPakPullRunner(tmp_path, None)
    runner.uploaded = []
    runner.on_uploaded = runner.uploaded.append
    return runner, calls, out


def _done(runner):
    assert _until(lambda: runner.snapshot()['status'] != 'running')
    return runner.snapshot()


@pytest.mark.parametrize('chosen, sub, dest', [
    ('', '', 'gdrive:converted/a.mp4'),
    ('  ', '', 'gdrive:converted/a.mp4'),
    ('/', '', 'gdrive:a.mp4'),
    ('/Movies/Q&A: 2024', '', 'gdrive:Movies/Q&A: 2024/a.mp4'),
    ('/Movies', 'Pack/Set 1', 'gdrive:Movies/Pack/Set 1/a.mp4'),
])
def test_a_video_goes_to_the_chosen_folder(pull, chosen, sub, dest):
    runner, calls, _ = pull
    runner.enqueue('a.mp4', direct_gdrive=True, export_folder=chosen, folder=sub)
    assert _done(runner)['status'] == 'completed'
    assert calls[0][3] == dest
    assert runner.uploaded == [dest.split(':', 1)[1]]


def test_another_video_with_that_name_is_not_replaced(pull, monkeypatch):
    runner, calls, out = pull
    out.update(text='Failed to copyurl: CopyURL failed: file already exist\n', code=1)
    monkeypatch.setattr(converter, 'drive_sizes', lambda target: {'a.mp4': {8}})
    runner.enqueue('a.mp4', direct_gdrive=True, export_folder='/Movies')
    snap = _done(runner)
    assert '--no-clobber' in calls[0]
    assert snap['status'] == 'failed' and 'was not replaced' in snap['error'] and runner.uploaded == []


@pytest.mark.parametrize('kw', [{'export_folder': '../x'}, {'folder': 'a/../..'}])
def test_a_bad_folder_is_refused_before_queueing(pull, kw):
    runner, calls, _ = pull
    with pytest.raises(ValueError, match='Invalid Google Drive folder'):
        runner.enqueue('a.mp4', direct_gdrive=True, **kw)
    assert not calls


def test_export_after_a_pull_uses_the_chosen_folder_as_it_is(tmp_path, monkeypatch):
    (tmp_path / 'Star').mkdir()
    (tmp_path / 'Star/a.mp4').write_bytes(b'x')
    seen, uploaded = [], []
    monkeypatch.setattr(converter, '_upload_file_to_gdrive', lambda src, folder, **_k: seen.append(folder))
    runner = converter.CloudExportRunner(tmp_path)
    runner.on_uploaded = uploaded.append
    runner.enqueue('Star/a.mp4', 'gdrive', remote_folder='/Movies/Q&A: 2024')
    assert _until(lambda: uploaded)
    assert seen == ['Movies/Q&A: 2024/Star'] and uploaded == ['Movies/Q&A: 2024/Star/a.mp4']


# --- "already on Drive" warning --------------------------------------------------------------

def test_videos_in_a_chosen_folder_stay_known_until_they_are_gone(tmp_path):
    there = {'gdrive:converted': (0, 'SSIS-001.mp4\n'), 'gdrive:Mine/A': (0, 'ABW-297.mp4\n'),
             'gdrive:': (0, 'other.mp4\n'), 'gdrive:Gone': (3, ''), 'gdrive:Busy': (1, '')}
    calls = []

    def run(argv, **_kw):
        calls.append(argv)
        code, text = there[argv[-1]]
        return SimpleNamespace(returncode=code, stdout=text.encode())
    index = CloudIndex(tmp_path, run=run, autostart=False)
    for name in ('Mine/A/ABW-297.mp4', 'Mine/A/ABW-298.mp4', 'IPX-100.mp4', 'Gone/IPX-200.mp4', 'Busy/IPX-300.mp4'):
        index.add(name)
    assert index.refresh()
    found = {code: index.find(f'https://missav.ws/en/{code}') for code in
             ('ssis-001', 'abw-297', 'abw-298', 'ipx-100', 'ipx-200', 'ipx-300')}
    assert found == {'ssis-001': 'converted/SSIS-001.mp4', 'abw-297': 'Mine/A/ABW-297.mp4', 'abw-298': '',
                     'ipx-100': '', 'ipx-200': '', 'ipx-300': 'Busy/IPX-300.mp4'}
    # Only the default folder is searched in depth; a chosen one is a plain listing.
    assert [('-R' in c) for c in calls] == [True] + [False] * 4
