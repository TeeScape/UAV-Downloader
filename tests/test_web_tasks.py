import threading

import pytest

from uav_downloader.web.tasks import TaskBoard


class _Runner:
    def __init__(self, items, running=None):
        self._lock = threading.RLock()
        self._queue = list(items)
        self._state = running or {'status': 'idle'}
        self.persisted = 0
        self.cancelled = False

    def _persist_locked(self):
        self.persisted += 1

    def cancel(self):
        self.cancelled = True
        self._queue.clear()


def _ids(board, kind):
    lane = next(l for l in board.snapshot()['lanes'] if l['kind'] == kind)
    return [q['id'] for q in lane['queued']], [q['name'] for q in lane['queued']]


def test_snapshot_describes_every_runner_shape():
    sub = _Runner([(None, 'a.mp4', 'th', 'auto', 'auto')],
                  {'status': 'running', 'path': 'x.mp4', 'mode': 'th', 'stage': 'asr', 'percent': 42, 'eta': '3m'})
    conv = _Runner([{'rel_path': 'b.mkv', 'preset': 'mp4_fast'}])
    exp = _Runner([{'rel_path': 'c.mp4', 'dest': 'gdrive'}])
    pp = _Runner([{'id': 'VN1', 'name': 'd.mp4', 'subtitle_mode': 'th', 'export_dest': 'gdrive',
                   'convert_preset': 'none', 'enhance_preset': 'none'}])
    enh = _Runner([(None, 'e.mp4', 'demosaic_ultra', True, {}, None)],
                  {'status': 'failed', 'path': 'z.mp4', 'error': 'boom'})
    b = TaskBoard({'subtitle': sub, 'convert': conv, 'export': exp, 'pikpak': pp, 'enhance': enh})
    snap = b.snapshot()
    lanes = {l['kind']: l for l in snap['lanes']}
    assert [l['kind'] for l in snap['lanes']] == ['subtitle', 'convert', 'enhance', 'export', 'pikpak']
    assert lanes['subtitle']['running']['percent'] == 42 and lanes['subtitle']['queued'][0]['name'] == 'a.mp4'
    assert lanes['convert']['queued'][0]['detail'] == 'mp4_fast'
    assert lanes['export']['queued'][0]['detail'] == '→ gdrive'
    assert lanes['pikpak']['queued'][0]['detail'] == 'sub th · → gdrive'
    assert lanes['enhance']['queued'][0]['detail'] == 'demosaic_ultra · preview'
    assert lanes['enhance']['last'] == {'status': 'failed', 'name': 'z.mp4', 'error': 'boom'}
    assert snap['total_running'] == 1 and snap['total_queued'] == 5


def test_move_remove_clear_stop():
    r = _Runner([{'rel_path': n} for n in 'abcd'])
    b = TaskBoard({'convert': r})
    ids, names = _ids(b, 'convert')
    b.move('convert', ids[3], 'top')
    assert _ids(b, 'convert')[1] == ['d', 'a', 'b', 'c']
    b.move('convert', ids[0], 'down')
    assert _ids(b, 'convert')[1] == ['d', 'b', 'a', 'c']
    b.move('convert', ids[1], 'up')
    assert _ids(b, 'convert')[1] == ['b', 'd', 'a', 'c']
    b.remove('convert', ids[2])
    assert _ids(b, 'convert')[1] == ['b', 'd', 'a']
    assert r.persisted == 4
    with pytest.raises(ValueError):
        b.remove('convert', ids[2])           # already gone (e.g. worker popped it)
    with pytest.raises(ValueError):
        b.move('convert', ids[0], 'sideways')
    with pytest.raises(ValueError):
        b.clear('nope')
    b.clear('convert')
    assert r._queue == []
    b.stop('convert')
    assert r.cancelled


# ---- pause / resume (real ConvertRunner, _run_one stubbed) ----
import time  # noqa: E402

from uav_downloader.web.converter import ConvertRunner  # noqa: E402


def _wait(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_pause_holds_queue_and_resume_starts_next(tmp_path, monkeypatch):
    for n in 'abc':
        (tmp_path / f'{n}.mkv').write_bytes(b'0')
    r = ConvertRunner(tmp_path)
    gate, ran = threading.Event(), []

    def fake_run(item):
        ran.append(item['rel_path'])
        gate.wait(3)
        with r._lock:
            r._state.update(status='completed')
    monkeypatch.setattr(r, '_run_one', fake_run)
    monkeypatch.setattr('shutil.which', lambda name: '/usr/bin/' + name)
    b = TaskBoard({'convert': r})

    r.enqueue('a.mkv', 'mp4_h264')
    assert _wait(lambda: ran == ['a.mkv'])
    r.enqueue('b.mkv', 'mp4_h264')
    lane = b.pause('convert')['lanes'][0]
    assert lane['paused'] is True and lane['can_pause'] is True
    gate.set()                                              # a finishes while paused
    assert _wait(lambda: r.snapshot()['status'] == 'completed')
    time.sleep(0.1)
    assert ran == ['a.mkv'] and [q['rel_path'] for q in r._queue] == ['b.mkv']
    r.enqueue('c.mkv', 'mp4_h264')                         # idle + paused: queued, not started
    time.sleep(0.1)
    assert ran == ['a.mkv'] and len(r._queue) == 2

    lane = b.resume('convert')['lanes'][0]
    assert lane['paused'] is False
    assert _wait(lambda: ran == ['a.mkv', 'b.mkv', 'c.mkv'])
    assert _wait(lambda: r.snapshot()['status'] == 'completed' and not r._queue)


def test_pause_unsupported_runner():
    b = TaskBoard({'convert': _Runner([])})
    assert b.snapshot()['lanes'][0]['can_pause'] is False
    with pytest.raises(ValueError):
        b.pause('convert')
    with pytest.raises(ValueError):
        b.resume('convert')


def test_no_second_worker_in_end_of_task_window(tmp_path, monkeypatch):
    """Task marked completed but its worker has not re-taken the lock yet: a new enqueue or a
    resume must queue the item for that worker, never start a second one."""
    for n in 'abc':
        (tmp_path / f'{n}.mkv').write_bytes(b'0')
    r = ConvertRunner(tmp_path)
    gate, ran, live, peak = threading.Event(), [], [0], [0]

    def fake_run(item):
        with r._lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        ran.append(item['rel_path'])
        with r._lock:
            r._state.update(status='completed')       # finished, worker not yet back in the loop
        gate.wait(3)
        with r._lock:
            live[0] -= 1
    monkeypatch.setattr(r, '_run_one', fake_run)
    monkeypatch.setattr('shutil.which', lambda name: '/usr/bin/' + name)

    r.enqueue('a.mkv', 'mp4_h264')
    assert _wait(lambda: ran == ['a.mkv'])
    r.pause()
    r.enqueue('b.mkv', 'mp4_h264')                     # status says completed, worker still alive
    r.resume()
    r.enqueue('c.mkv', 'mp4_h264')
    time.sleep(0.1)
    assert ran == ['a.mkv'] and len(r._queue) == 2      # nothing started beside the live worker
    gate.set()
    assert _wait(lambda: ran == ['a.mkv', 'b.mkv', 'c.mkv'])
    assert _wait(lambda: not r._queue and not r._worker_busy_locked())
    assert peak[0] == 1


def test_paused_lanes_survive_restart(tmp_path, monkeypatch):
    (tmp_path / 'a.mkv').write_bytes(b'0')
    monkeypatch.setattr('shutil.which', lambda name: '/usr/bin/' + name)
    r1 = ConvertRunner(tmp_path)
    b1 = TaskBoard({'convert': r1, 'export': _Runner([])}, state_dir=tmp_path / 'st')
    b1.pause('convert')
    assert (tmp_path / 'st' / 'tasks_paused.json').read_text() == '["convert"]'

    r2 = ConvertRunner(tmp_path)                       # "restart"
    ran = []
    monkeypatch.setattr(r2, '_run_one', lambda item: ran.append(item['rel_path']))
    b2 = TaskBoard({'convert': r2}, state_dir=tmp_path / 'st')
    assert r2.is_paused()
    r2.enqueue('a.mkv', 'mp4_h264')                    # e.g. a restored queue item
    time.sleep(0.1)
    assert ran == [] and len(r2._queue) == 1
    b2.resume('convert')
    assert _wait(lambda: ran == ['a.mkv'])
    assert (tmp_path / 'st' / 'tasks_paused.json').read_text() == '[]'


def test_bad_pause_file_is_ignored(tmp_path):
    st = tmp_path / 'st'; st.mkdir()
    (st / 'tasks_paused.json').write_text('{not json')
    r = ConvertRunner(tmp_path)
    TaskBoard({'convert': r}, state_dir=st)
    assert not r.is_paused()
    (st / 'tasks_paused.json').write_text('["convert", "nope", 3]')
    TaskBoard({'convert': r}, state_dir=st)
    assert r.is_paused()
