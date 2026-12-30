"""The cloud export queue survives a service restart."""
import threading
import time

import pytest

from uav_downloader.web import converter
from uav_downloader.web.history import HistoryLog
from uav_downloader.web.task_store import TaskStore
from uav_downloader.web.tasks import TaskBoard


def _wait(check):
    deadline = time.monotonic() + 5
    while not check() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert check()


SAVED = {'dest': 'gdrive', 'remote_folder': '', 'include_subtitles': True, 'delete_after_export': False}


class Uploads:
    """Fake uploader: each upload blocks until released, or fails when told to."""

    def __init__(self):
        self.names, self.go, self.fail = [], threading.Event(), False

    def __call__(self, src, folder, **_kw):
        self.names.append(src.name)
        assert self.go.wait(5)
        if self.fail:
            raise ValueError('Google Drive upload failed: exit code 143')


@pytest.fixture
def rig(tmp_path, monkeypatch):
    root = tmp_path / 'media'
    root.mkdir()
    for name in 'abc':
        (root / f'{name}.mp4').write_bytes(b'x')
    up = Uploads()
    monkeypatch.setattr(converter, 'gdrive_available', lambda **_kw: True)
    monkeypatch.setattr(converter, '_upload_file_to_gdrive', up)
    monkeypatch.setattr(converter.CloudExportRunner, 'STOP_GRACE', 0.05)
    history = HistoryLog(tmp_path / 'state')

    def runner():
        return converter.CloudExportRunner(root, history=history, task_store=TaskStore(tmp_path / 'state'))

    def saved():
        return [j['path'] for j in TaskStore(tmp_path / 'state').snapshot().get('export', [])]

    yield type('Rig', (), dict(root=root, up=up, history=history, runner=staticmethod(runner),
                               saved=staticmethod(saved), state=tmp_path / 'state'))
    up.go.set()


def _fill(r):
    r.enqueue('a.mp4', 'gdrive', remote_folder='Mine', delete_after_export=True)
    r.enqueue('b.mp4', 'gdrive')
    r.enqueue('c.mp4', 'gdrive')


def test_running_and_queued_uploads_are_saved_until_done(rig):
    _fill(rig.runner())
    assert rig.saved() == ['a.mp4', 'b.mp4', 'c.mp4']
    rig.up.go.set()
    _wait(lambda: rig.saved() == [])
    assert rig.up.names == ['a.mp4', 'b.mp4', 'c.mp4']


def test_restart_during_an_upload_resumes_everything(rig):
    first = rig.runner()
    _fill(first)
    _wait(lambda: rig.up.names)
    first.close()                 # SIGTERM reaches the app...
    rig.up.fail = True
    rig.up.go.set()               # ...and rclone, which dies
    first._thread.join(5)
    assert rig.saved() == ['a.mp4', 'b.mp4', 'c.mp4'] and rig.history.count() == 0

    rig.up.fail, rig.up.names = False, []
    second = rig.runner()
    second.restore()
    _wait(lambda: rig.saved() == [] and rig.history.count() == 3)
    assert rig.up.names == ['a.mp4', 'b.mp4', 'c.mp4']
    assert sorted(p.name for p in rig.root.iterdir()) == ['b.mp4', 'c.mp4']  # only a had auto-clean
    assert any('GDrive:Mine' in row['detail'] for row in rig.history.list())


def _again(rig, monkeypatch, *delays):
    monkeypatch.setattr(converter.CloudExportRunner, 'RETRY_DELAYS', delays)
    rig.up.fail = True
    rig.up.go.set()
    return rig.runner()


def test_a_failed_upload_is_tried_again_and_only_the_last_failure_is_logged(rig, monkeypatch):
    r = _again(rig, monkeypatch, 0.05, 0.05)
    r.enqueue('a.mp4', 'gdrive')
    _wait(lambda: rig.history.count() == 1 and rig.saved() == [])
    assert rig.up.names == ['a.mp4'] * 3 and rig.history.list()[0]['status'] == 'failed' and r._waiting == []


def test_a_retry_that_works_finishes_as_usual(rig, monkeypatch):
    r = _again(rig, monkeypatch, 60)
    r.enqueue('a.mp4', 'gdrive', delete_after_export=True)
    _wait(lambda: r._waiting and not r._worker_busy_locked())
    assert (rig.root / 'a.mp4').is_file() and rig.history.count() == 0
    assert 'trying again in 1 min' in r.snapshot()['error']
    board = TaskBoard({'export': r})
    lane = board.snapshot()['lanes'][0]
    assert lane['waiting'][0]['name'] == 'a.mp4' and 'exit code 143' in lane['waiting'][0]['error']
    assert board.uses('a.mp4') and not board.uses('a.mp4', ignore='export')
    rig.up.fail = False
    board.retry('export', lane['waiting'][0]['id'])
    _wait(lambda: rig.history.count() == 1 and rig.saved() == [])
    assert rig.history.list()[0]['status'] == 'completed' and not (rig.root / 'a.mp4').exists()
    with pytest.raises(ValueError):
        board.retry('export', lane['waiting'][0]['id'])


def test_a_waiting_retry_survives_a_restart_and_does_not_block_others(rig, monkeypatch):
    r = _again(rig, monkeypatch, 60)
    r.enqueue('a.mp4', 'gdrive', remote_folder='Mine')
    _wait(lambda: r._waiting and not r._worker_busy_locked())
    due = r._waiting[0]['retry_at']
    r.close()
    rig.up.fail, rig.up.names = False, []
    second = rig.runner()
    second.restore()
    assert rig.up.names == [] and rig.saved() == ['a.mp4']
    assert (second._waiting[0]['retry_at'], second._waiting[0]['tries']) == (due, 1)
    second.enqueue('b.mp4', 'gdrive')
    _wait(lambda: rig.saved() == ['a.mp4'] and rig.up.names == ['b.mp4'])
    _wait(lambda: not second._worker_busy_locked())
    second.enqueue('a.mp4', 'gdrive', remote_folder='Mine')  # by hand: replaces the waiting try
    _wait(lambda: rig.saved() == [])
    assert rig.up.names == ['b.mp4', 'a.mp4'] and second._waiting == []


@pytest.mark.parametrize('how', ['remove', 'clear', 'stop'])
def test_only_remove_drops_a_waiting_retry(rig, monkeypatch, how):
    r = _again(rig, monkeypatch, 60)
    r.enqueue('a.mp4', 'gdrive')
    _wait(lambda: r._waiting and not r._worker_busy_locked())
    board = TaskBoard({'export': r})
    board.remove('export', board.snapshot()['lanes'][0]['waiting'][0]['id']) if how == 'remove' else getattr(board, how)('export')
    assert rig.saved() == ([] if how == 'remove' else ['a.mp4']) == [i['rel_path'] for i in r._waiting]
    assert board.snapshot()['total_waiting'] == len(r._waiting) and (rig.root / 'a.mp4').is_file()


def _pikpak(monkeypatch):
    from uav_downloader.web import pikpak
    sent = []
    monkeypatch.setattr(pikpak, 'available', lambda: True)
    monkeypatch.setattr(converter, 'ensure_pikpak_folder', lambda _p: 'id')
    monkeypatch.setattr(converter, '_upload_file_to_pikpak', lambda f, *_a, **_k: sent.append((f.name, f.read_bytes())))
    return sent


def test_a_file_is_kept_while_another_upload_of_it_waits(rig, monkeypatch):
    r, _sent = _again(rig, monkeypatch, 60), _pikpak(monkeypatch)
    r.enqueue('a.mp4', 'gdrive')
    _wait(lambda: r._waiting and not r._worker_busy_locked())
    r.enqueue('a.mp4', 'pikpak', delete_after_export=True)
    _wait(lambda: rig.history.count() == 1 and not r._worker_busy_locked())
    assert (rig.root / 'a.mp4').is_file() and r.snapshot()['kept_in_use'] and len(r._waiting) == 1


def test_a_corrected_subtitle_reaches_pikpak_when_sent_again(rig, monkeypatch):
    r, sent = _again(rig, monkeypatch, 60), _pikpak(monkeypatch)
    (rig.root / 'a.th.srt').write_bytes(b'old')
    r.enqueue('a.mp4', 'both')
    _wait(lambda: r._waiting and not r._worker_busy_locked())
    r.close()
    (rig.root / 'a.th.srt').write_bytes(b'new one')
    rig.up.fail = False
    again = rig.runner()
    again.restore()  # what was sent survives the restart too
    again.enqueue('a.mp4', 'both')
    _wait(lambda: rig.history.count() == 1)
    assert sent == [('a.mp4', b'x'), ('a.th.srt', b'old'), ('a.th.srt', b'new one')]


@pytest.mark.parametrize('text', [
    'Google Drive is no longer connected. Reconnect it on the server', 'Google Drive is full or over its quota.',
    'This Google Drive folder is no longer there. Choose the folder again'])
def test_a_failure_that_needs_a_person_is_reported_at_once(rig, monkeypatch, text):
    r = _again(rig, monkeypatch, 60)

    def refuse(*_a, **_k):
        raise ValueError('Google Drive upload failed: ' + text)
    monkeypatch.setattr(converter, '_upload_file_to_gdrive', refuse)
    r.enqueue('a.mp4', 'gdrive')
    _wait(lambda: rig.history.count() == 1)
    assert r._waiting == []


def test_a_retry_to_both_clouds_does_not_upload_to_pikpak_twice(rig, monkeypatch):
    from uav_downloader.web import pikpak
    r, sent = _again(rig, monkeypatch, 0.05), []
    monkeypatch.setattr(pikpak, 'available', lambda: True)
    monkeypatch.setattr(converter, 'ensure_pikpak_folder', lambda _p: 'id')
    monkeypatch.setattr(converter, '_upload_file_to_pikpak', lambda f, *_a, **_k: sent.append(f.name))
    r.enqueue('a.mp4', 'both')
    _wait(lambda: rig.history.count() == 1)
    assert sent == ['a.mp4'] and rig.up.names == ['a.mp4'] * 2


def test_cancel_and_queue_edits_are_saved(rig):
    r = rig.runner()
    _fill(r)
    board = TaskBoard({'export': r})
    board.remove('export', board.snapshot()['lanes'][0]['queued'][0]['id'])
    assert rig.saved() == ['a.mp4', 'c.mp4']
    r.cancel()
    assert rig.saved() == []


def test_missing_file_does_not_block_the_rest_and_pause_holds(rig):
    TaskStore(rig.state).set_jobs('export', [
        {'path': 'gone.mp4', **SAVED}, {'path': 'b.mp4', **SAVED}])
    r = rig.runner()
    r.pause()
    r.restore()
    assert rig.up.names == [] and rig.saved() == ['b.mp4']
    r.resume()
    rig.up.go.set()
    _wait(lambda: rig.saved() == [])
    assert rig.up.names == ['b.mp4']
