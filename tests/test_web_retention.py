import time
import json
import os
import subprocess
from pathlib import Path

import pytest

from uav_downloader.web import converter, retention as rt

NOW = 1_800_000_000.0
OLD = NOW - 30 * 86400


import datetime


def _mt(t=OLD):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).isoformat().replace('+00:00', 'Z')


def _file(root: Path, rel: str, size: int, mtime: float = OLD) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b'x' * size)
    os.utime(p, (mtime, mtime))
    return p


class FakeRclone:
    def __init__(self, listing: dict[str, list[dict]], fail: set[str] = frozenset()):
        self.listing, self.fail, self.calls = listing, fail, []

    def __call__(self, argv, **kw):
        assert argv[1] == 'lsjson'
        target = argv[2]
        self.calls.append(target)
        if target in self.fail:
            return subprocess.CompletedProcess(argv, 3, b'', b'boom')
        if target not in self.listing:
            return subprocess.CompletedProcess(argv, 3, b'', b'error listing: directory not found')
        return subprocess.CompletedProcess(argv, 0, json.dumps(self.listing[target]).encode(), b'')


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(converter, 'gdrive_available', lambda fresh=False: True)
    monkeypatch.setattr(converter, 'gdrive_remote', lambda: 'gdrive')
    monkeypatch.setattr(converter, 'default_cloud_folder', lambda kind='gdrive': 'converted')
    root, state = tmp_path / 'dl', tmp_path / 'state'
    root.mkdir(); state.mkdir()
    return root, state


def _make(state, root, fake, history=None):
    return rt.Retention(state, root, run=fake, clock=lambda: NOW, autostart=False, history=history)


def test_deletes_only_old_files_verified_on_drive(env):
    root, state = env
    keep_new = _file(root, 'A/new.mp4', 10, mtime=NOW - 3600)
    same = _file(root, 'A/same.mp4', 10)
    cover = _file(root, 'A/same.jpg', 4)
    diff = _file(root, 'A/diff.mp4', 10)
    missing = _file(root, 'A/missing.mp4', 10)
    retimed = _file(root, 'A/retimed.mp4', 10)
    notime = _file(root, 'A/notime.mp4', 10)
    part = _file(root, 'A/dl.mp4.part', 10)
    work = _file(root, 'A/uav-remux-1/x.mp4', 10)
    hidden = _file(root, 'A/.hidden.mp4', 10)
    fake = FakeRclone({'gdrive:converted/A': [
        {'Name': 'same.mp4', 'Size': 10, 'ModTime': _mt()}, {'Name': 'same.jpg', 'Size': 4, 'ModTime': _mt()},
        {'Name': 'diff.mp4', 'Size': 9, 'ModTime': _mt()}, {'Name': 'new.mp4', 'Size': 10, 'ModTime': _mt()},
        {'Name': 'retimed.mp4', 'Size': 10, 'ModTime': _mt(OLD + 3600)}, {'Name': 'notime.mp4', 'Size': 10},
    ]})
    hist = []
    class H:
        def record(self, *a, **k): hist.append((a, k))
    r = _make(state, root, fake, history=H())

    prev = r.scan(delete=False)
    assert prev['matched'] == 2 and prev['bytes'] == 14 and prev['deleted'] == 0
    assert prev['not_on_drive'] == 1 and prev['size_mismatch'] == 3
    assert same.exists() and not hist  # preview never deletes or logs

    res = r.scan(delete=True)
    assert res['deleted'] == 2 and res['freed_bytes'] == 14
    assert not same.exists() and not cover.exists()
    for p in (keep_new, diff, retimed, notime, missing, part, work, hidden):
        assert p.exists(), p
    assert fake.calls == ['gdrive:converted/A'] * 2
    assert hist and hist[0][0][0] == 'retention'
    assert json.loads((state / 'retention.json').read_text())['last']['deleted'] == 2


def test_listing_failure_keeps_files(env):
    root, state = env
    f = _file(root, 'B/a.mp4', 5)
    r = _make(state, root, FakeRclone({}, fail={'gdrive:converted/B'}))
    res = r.scan(delete=True)
    assert f.exists() and res['deleted'] == 0 and res['list_errors'] == 1 and res['error']


def test_root_files_and_settings_validation(env):
    root, state = env
    f = _file(root, 'top.mp4', 3)
    r = _make(state, root, FakeRclone({'gdrive:converted': [{'Name': 'top.mp4', 'Size': 3, 'ModTime': _mt()}]}))
    assert r.status()['enabled'] is False
    assert r.update({'enabled': True, 'days': 7})['days'] == 7
    for bad in ({'days': 0}, {'days': 'x'}, {'days': True}, {'days': 7.9}, {'days': '7'},
                {'enabled': 'yes'}, {'other': 1}, {'days': 3, 'enabled': 'yes'}):
        with pytest.raises(ValueError):
            r.update(bad)
    assert r.status()['days'] == 7  # a rejected request changes nothing
    r2 = _make(state, root, FakeRclone({'gdrive:converted': [{'Name': 'top.mp4', 'Size': 3, 'ModTime': _mt()}]}))
    assert r2.status()['enabled'] is True and r2.status()['days'] == 7
    assert r2.scan(delete=True)['deleted'] == 1 and not f.exists()


def test_drive_not_configured(env, monkeypatch):
    root, state = env
    f = _file(root, 'a.mp4', 3)
    monkeypatch.setattr(converter, 'gdrive_available', lambda fresh=False: False)
    res = _make(state, root, FakeRclone({})).scan(delete=True)
    assert f.exists() and 'not configured' in res['error']


def test_odd_names_do_not_abort_the_scan(env):
    root, state = env
    odd = _file(root, ' . /x.mp4', 3)
    odd2 = _file(root, 'ok/...', 3)
    good = _file(root, 'ok/good.mp4', 3)
    fake = FakeRclone({'gdrive:converted/ok': [{'Name': 'good.mp4', 'Size': 3, 'ModTime': _mt()}]})
    res = _make(state, root, fake).scan(delete=True)
    assert not good.exists() and odd.exists() and odd2.exists()
    assert res['deleted'] == 1 and res['list_errors'] == 1


def test_busy_runner_blocks_delete_but_not_preview(env):
    root, state = env
    f = _file(root, 'a.mp4', 3)
    fake = FakeRclone({'gdrive:converted': [{'Name': 'a.mp4', 'Size': 3, 'ModTime': _mt()}]})
    r = rt.Retention(state, root, run=fake, clock=lambda: NOW, autostart=False, is_busy=lambda: True)
    res = r.scan(delete=True)
    assert f.exists() and res['deleted'] == 0 and res['busy'] and 'idle' in res['error']
    assert r.scan(delete=False)['matched'] == 1


def test_days_override_is_validated_and_used(env):
    root, state = env
    _file(root, 'young.mp4', 3, mtime=NOW - 5 * 86400)
    fake = FakeRclone({'gdrive:converted': [{'Name': 'young.mp4', 'Size': 3, 'ModTime': _mt(NOW - 5 * 86400)}]})
    r = _make(state, root, fake)
    def preview(**kw):
        assert r.run_now(delete=False, **kw)['running'] is True     # returns at once
        for _ in range(300):
            st = r.status()
            if not st['running']:
                return st
            time.sleep(0.01)
        raise AssertionError('preview did not finish')
    st = preview()
    assert st['last']['matched'] == 0 and st['files'] == []          # saved days = 14
    st = preview(days=3)                                             # override
    assert st['last']['matched'] == 1 and st['files'] == [{'path': 'young.mp4', 'size': 3}]
    with pytest.raises(ValueError):
        r.run_now(delete=False, days=0)
    assert r.status()['running'] is False                    # a bad request must not leave the flag set


def test_manual_run_cannot_double_start(env):
    root, state = env
    r = _make(state, root, FakeRclone({}))
    r._running = True
    with pytest.raises(ValueError):
        r.run_now(delete=True)


def test_task_starting_mid_cleanup_stops_deleting(env):
    root, state = env
    a, b = _file(root, 'a.mp4', 3), _file(root, 'b.mp4', 3)
    fake = FakeRclone({'gdrive:converted': [{'Name': n, 'Size': 3, 'ModTime': _mt()} for n in ('a.mp4', 'b.mp4')]})
    calls = iter([False, False, True])  # idle at start + first file, busy before second
    logged = []

    class H:
        def record(self, *a, **k):
            logged.append(a)

    r = rt.Retention(state, root, run=fake, clock=lambda: NOW, autostart=False,
                     is_busy=lambda: next(calls, True), history=H())
    res = r.scan(delete=True)
    assert res['busy'] and res['deleted'] == 1 and (a.exists() != b.exists())
    assert logged  # the one deleted file is still logged


def test_the_server_deletes_nothing_while_a_failed_upload_waits(tmp_path, monkeypatch):
    from uav_downloader.web import server
    from uav_downloader.web.queue import QueueManager
    made = {}
    for mod, cls in ((server.retention_mod, 'Retention'), (server.converter_mod, 'CloudExportRunner')):
        real = getattr(mod, cls)
        monkeypatch.setattr(mod, cls, lambda *a, _r=real, _n=cls, **k: made.setdefault(_n, _r(*a, **k)))
    q = QueueManager(tmp_path / 'out', tmp_path / 'state', autostart=False)
    s = server.make_server('127.0.0.1', 0, 'test-only-Z9k2W5m8P3r6D1v4J7x0N2c5', q)
    try:
        assert not made['Retention']._is_busy()
        made['CloudExportRunner']._waiting.append(
            {'rel_path': 'a.mp4', 'dest': 'pikpak', 'retry_at': 9e9, 'error': 'x'})
        assert made['Retention']._is_busy()
    finally:
        made['CloudExportRunner']._waiting.clear()
        s.server_close()
        q.close()
