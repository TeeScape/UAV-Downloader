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


def test_real_failure_is_logged_and_not_repeated(rig):
    rig.up.fail = True
    rig.up.go.set()
    rig.runner().enqueue('a.mp4', 'gdrive')
    _wait(lambda: rig.history.count() == 1 and rig.saved() == [])
    assert rig.history.list()[0]['status'] == 'failed'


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
