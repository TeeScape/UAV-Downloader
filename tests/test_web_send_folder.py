"""Sending a whole PikPak folder to Google Drive."""
import io
import json
import threading
import time

import pytest

from uav_downloader.web import converter, pikpak, routes_files
from uav_downloader.web.history import HistoryLog
from uav_downloader.web.task_store import TaskStore


def _until(check, timeout=8):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(.01)
    return False


def _f(i, name, mime=''):
    return {'id': i, 'name': name, 'kind': 'file', 'size': 5, 'mime': mime}


def _d(i, name):
    return {'id': i, 'name': name, 'kind': 'folder', 'size': 0, 'mime': ''}


TREE = {
    ('top', ''): ([_d('sub', 'Set: 1/2'), _d('dots', '..'), _f('a', '001.jpg')], 'p2'),
    ('top', 'p2'): ([_f('b', '002.jpg'), _f('z', 'notes.txt'), _f('s', 'song.mp3', 'audio/mpeg')], ''),
    ('sub', ''): ([_f('c', '001.jpg'), _f('v', 'Clip.mkv')], ''),
    ('dots', ''): ([_f('d', 'x.png')], ''),
    ('empty', ''): ([_f('t', 'a.txt')], ''),
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    class Env:
        sent, alerts = [], []
        gate, listed = threading.Event(), threading.Event()
        history, store = HistoryLog(tmp_path / 'state'), TaskStore(tmp_path / 'state')

        def runner(self, store=None):
            return pikpak.PikPakPullRunner(tmp_path / 'dl', None, history=self.history, task_store=store or self.store,
                                           notifier=type('N', (), {'notify': lambda _s, *a: self.alerts.append(a)})())
    env = Env()
    env.sent, env.alerts = [], []
    env.gate.set()

    def ls(folder, token=''):
        env.listed.set()
        env.gate.wait(5)
        items, nxt = TREE[(folder, token)]
        return {'items': items, 'next': nxt}

    class Proc:
        returncode = None

        def __init__(self, argv, **_kw):
            env.sent.append(argv[3])
            self.stderr = io.StringIO('')

        def wait(self, timeout=None):
            self.returncode = 0
    monkeypatch.setattr(pikpak, 'list_folder', ls)
    monkeypatch.setattr(pikpak, 'get_info', lambda i: _f(i, 'a.jpg') if i == 'a' else _d(i, 'Top'))
    monkeypatch.setattr(pikpak, 'run_cli', lambda *a, **k: 'https://dl.example/x\n')
    monkeypatch.setattr(pikpak.subprocess, 'Popen', Proc)
    env.there = {}
    monkeypatch.setattr(converter, 'drive_sizes', lambda target: env.there.get(target))
    monkeypatch.setattr(converter, 'gdrive_remote', lambda: 'gdrive')
    monkeypatch.setattr(converter, 'default_cloud_folder', lambda kind='gdrive': 'converted')
    return env


ALL = ['gdrive:Mine/Top/001.jpg', 'gdrive:Mine/Top/002.jpg', 'gdrive:Mine/Top/song.mp3',
       'gdrive:Mine/Top/Set: 1_2/001.jpg', 'gdrive:Mine/Top/Set: 1_2/Clip.mkv', 'gdrive:Mine/Top/_/x.png']


def _idle(runner):
    return _until(lambda: runner._worker_thread is None)


def test_every_page_and_subfolder_is_sent(env):
    runner = env.runner()
    runner.enqueue_folder('top', folder='Top', export_folder='/Mine')
    assert _idle(runner) and env.sent == ALL
    row = next(r for r in env.history.list() if r['name'] == 'Top')
    assert row['status'] == 'completed' and row['detail'] == 'Folder → Google Drive: 6 files queued · 1 of other types skipped'
    assert env.store.snapshot() == {}


def test_files_go_before_work_queued_later(env):
    runner = env.runner()
    env.gate.clear()
    runner.enqueue_folder('top', folder='Top', export_folder='/Mine')
    runner.enqueue('a', direct_gdrive=True, export_folder='/Later')
    env.gate.set()
    assert _idle(runner) and env.sent == ALL + ['gdrive:Later/a.jpg']


def test_cancel_while_reading_sends_nothing(env):
    runner = env.runner()
    env.gate.clear()
    runner.enqueue_folder('top', export_folder='/Mine')
    assert env.listed.wait(5)
    runner.cancel()
    env.gate.set()
    assert _idle(runner) and env.sent == [] and env.alerts == []
    assert env.history.list()[0]['status'] == 'cancelled' and env.store.snapshot() == {}


def test_a_restart_while_reading_starts_the_folder_again(env, tmp_path):
    runner = env.runner()
    env.gate.clear()
    runner.enqueue_folder('top', folder='Top', export_folder='/Mine')
    assert env.listed.wait(5)
    runner.close()
    env.gate.set()
    assert _idle(runner) and env.sent == [] and env.history.count() == 0
    again = env.runner(TaskStore(tmp_path / 'state'))
    again.restore()
    assert _until(lambda: len(env.sent) == 6) and _idle(again) and env.sent == ALL


def test_the_folder_is_saved_as_its_files(env):
    runner = env.runner()
    env.gate.clear()
    runner.enqueue_folder('top', folder='Top', export_folder='/Mine')
    runner.pause()
    env.gate.set()
    assert _idle(runner) and env.sent == []
    saved = env.store.snapshot()['pikpak']
    assert len(saved) == 6 and not any(j.get('tree') for j in saved) and json.dumps(saved)
    runner.resume()
    assert _idle(runner) and env.sent == ALL


@pytest.mark.parametrize('folder, limit, reason', [('empty', 9, 'No video, audio or image'), ('top', 3, 'More than 3 files')])
def test_nothing_is_sent_when_the_folder_cannot_be_sent_whole(env, monkeypatch, folder, limit, reason):
    monkeypatch.setattr(pikpak, 'MAX_FOLDER_FILES', limit)
    runner = env.runner()
    runner.enqueue_folder(folder)
    assert _idle(runner) and env.sent == []
    row = env.history.list()[0]
    assert row['status'] == 'failed' and reason in row['detail'] and len(env.alerts) == 1


@pytest.mark.parametrize('args', [('', {}), ('a', {}), ('top', {'folder': '../x'}), ('top', {'export_folder': 'a/..'})])
def test_bad_requests_are_refused(env, args):
    with pytest.raises(ValueError):
        env.runner().enqueue_folder(args[0], **args[1])


def test_route(env):
    route, sent = routes_files.POST_ROUTES['/api/pikpak/send-folder'], []
    runner = env.runner()
    ctx = type('C', (), {'pikpak_runner': runner})
    req = type('R', (), {'_send': lambda _s, *a: sent.append(a)})()
    route(req, {'id': 'top', 'folder': 'Top', 'export_folder': '/Mine'}, ctx)
    assert sent[0][0] == 202 and _idle(runner) and env.sent == ALL
    for bad in ({}, {'id': 1}, {'id': 'top', 'x': ''}):
        with pytest.raises(ValueError):
            route(req, bad, ctx)
