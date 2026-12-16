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
