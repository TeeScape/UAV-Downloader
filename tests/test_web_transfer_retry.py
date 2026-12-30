"""A PikPak transfer or a picture that failed is tried again, like a cloud export."""
import io
import subprocess
import time

import pytest

from uav_downloader.web import converter, pikpak
from uav_downloader.web.drive_target import worth_retry
from uav_downloader.web.history import HistoryLog
from uav_downloader.web.task_store import TaskStore
from uav_downloader.web.tasks import TaskBoard


def _wait(check):
    deadline = time.monotonic() + 10
    while not check() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert check()


class Proc:
    def __init__(self, line, rc):
        self.stderr, self.returncode = io.StringIO(line), rc

    def wait(self, timeout=None):
        return self.returncode

    poll = wait


@pytest.fixture
def rig(tmp_path, monkeypatch):
    class Rig:
        root, down, sent = tmp_path / 'media', True, []
        history = HistoryLog(tmp_path / 'state')

        def runner(self, *delays):
            monkeypatch.setattr(pikpak.PikPakPullRunner, 'RETRY_DELAYS', delays or (60,))
            return pikpak.PikPakPullRunner(self.root, None, history=self.history, task_store=TaskStore(tmp_path / 'state'))

        def saved(self):
            return [j['name'] for j in TaskStore(tmp_path / 'state').snapshot().get('pikpak', [])]

    rig = Rig()
    rig.root.mkdir()

    def popen(argv, stderr=None, **_kw):
        rig.sent.append(argv[2])
        if argv[1] == 'download':
            from pathlib import Path
            Path(argv[-1]).write_bytes(b'half' if rig.down else b'whole')
        return Proc('ERROR : i/o timeout\n' if rig.down else '', int(rig.down))
    monkeypatch.setattr(pikpak, 'get_info', lambda fid: {
        'id': fid, 'name': fid + ('.jpg' if fid.startswith('pic') else '.mp4'), 'kind': 'file', 'size': 5,
        'mime': 'image/jpeg' if fid.startswith('pic') else 'video/mp4'})
    monkeypatch.setattr(pikpak, 'run_cli', lambda _cmd, fid, *_a, **_k: f'https://dl.example/{fid}')
    monkeypatch.setattr(pikpak.subprocess, 'Popen', popen)
    return rig


def _idle(r):
    return not r._worker_busy_locked()


def test_a_direct_send_waits_survives_a_restart_and_is_sent(rig):
    r = rig.runner()
    r.enqueue('vid1', direct_gdrive=True)
    _wait(lambda: r._waiting and _idle(r))
    assert rig.history.count() == 0 and 'trying again in 1 min' in r.snapshot()['error']
    r.close()
    rig.down = False
    again = rig.runner()
    again.restore()
    assert rig.saved() == ['vid1.mp4'] and len(rig.sent) == 1
    board = TaskBoard({'pikpak': again})
    assert board.snapshot()['lanes'][0]['waiting'][0]['name'] == 'vid1.mp4'
    board.retry('pikpak', '')
    _wait(lambda: rig.history.count() == 1 and rig.saved() == [])
    assert rig.history.list()[0]['status'] == 'completed' and len(rig.sent) == 2


def test_a_direct_send_gives_up_after_the_last_try(rig):
    rig.runner(0.02, 0.02).enqueue('vid1', direct_gdrive=True)
    _wait(lambda: rig.history.count() == 1)
    assert len(rig.sent) == 3 and rig.history.list()[0]['status'] == 'failed'


def test_a_cut_off_pull_leaves_no_half_video_and_is_pulled_again(rig):
    r = rig.runner()
    r.enqueue('vid1', subtitle_mode='none')
    _wait(lambda: r._waiting and _idle(r))
    assert list(rig.root.iterdir()) == []
    rig.down = False
    r.retry_now(list(r._waiting))
    _wait(lambda: rig.history.count() == 1)
    assert [(p.name, p.read_bytes()) for p in rig.root.iterdir()] == [('vid1.mp4', b'whole')]


def test_a_step_that_fails_after_the_pull_does_not_pull_again(rig):
    rig.down = False
    r = rig.runner()

    class Broken:
        def enqueue(self, *_a, **_k):
            raise ValueError('i/o timeout')
    r._convert_runner = Broken()
    r.enqueue('vid1', subtitle_mode='none', convert_preset='mp4_smart')
    _wait(lambda: rig.history.count() == 1)
    assert r._waiting == [] and [p.name for p in rig.root.iterdir()] == ['vid1.mp4']


def test_sending_again_by_hand_replaces_the_waiting_try_and_cancel_drops_it(rig):
    r = rig.runner()
    r.enqueue('vid1', direct_gdrive=True)
    _wait(lambda: r._waiting and _idle(r))
    r.enqueue('vid1', direct_gdrive=True)
    _wait(lambda: len(rig.sent) == 2 and r._waiting and _idle(r))
    assert len(r._waiting) == 1 and r._waiting[0]['tries'] == 1
    r.cancel()  # stops what runs and is queued; the failed one still waits
    assert len(r._waiting) == 1 and rig.saved() == ['vid1.mp4']


def test_failed_pictures_come_back_together_and_make_one_history_row(rig):
    r = rig.runner()
    for n in range(4):
        r.enqueue(f'pic{n}', direct_gdrive=True)
    _wait(lambda: len(r._waiting) == 4 and _idle(r))
    assert len({i['retry_at'] for i in r._waiting}) == 1 and rig.history.count() == 0
    rig.down = False
    r.retry_now(list(r._waiting))
    _wait(lambda: rig.history.count() == 1 and _idle(r))
    assert rig.history.list()[0]['detail'].startswith('4 images')


def test_exported_pictures_are_tried_again(rig, monkeypatch):
    def upload(src, *_a, **_k):
        rig.sent.append(src.name)
        if len(rig.sent) == 1:
            raise ValueError('Google Drive upload failed: i/o timeout')
    monkeypatch.setattr(converter, 'gdrive_available', lambda **_k: True)
    monkeypatch.setattr(converter, '_upload_file_to_gdrive', upload)
    monkeypatch.setattr(converter.CloudExportRunner, 'RETRY_DELAYS', (0.02,))
    (rig.root / 'a.jpg').write_bytes(b'x')
    converter.CloudExportRunner(rig.root, history=rig.history).enqueue('a.jpg', 'gdrive')
    _wait(lambda: rig.history.count() == 1)
    assert rig.sent == ['a.jpg'] * 2 and rig.history.list()[0]['status'] == 'completed'


@pytest.mark.parametrize('exc, tried_again', [
    (subprocess.TimeoutExpired('pikpak', 60), True), (ValueError('PikPak: connection reset'), True),
    (ValueError('No video, audio or image files in this folder'), False), (ValueError('PikPak: not logged in'), False)])
def test_reading_a_folder_is_tried_again_only_when_pikpak_did_not_answer(rig, monkeypatch, exc, tried_again):
    monkeypatch.setattr(pikpak, 'get_info', lambda fid: {'id': fid, 'name': 'Set', 'kind': 'folder', 'size': 0, 'mime': ''})

    def listing(*_a):
        raise exc
    monkeypatch.setattr(pikpak, 'list_folder', listing)
    r = rig.runner()
    r.enqueue_folder('folder1')
    _wait(lambda: _idle(r))
    assert bool(r._waiting) is tried_again and rig.history.count() == (0 if tried_again else 1)


def test_which_failures_are_worth_another_try():
    assert worth_retry(ValueError('dial tcp: i/o timeout'))
    # A page shown for a moment, or a sign-in that could not be renewed without a network.
    for text in ("Google Drive upload failed: invalid character '<' looking for beginning of value", 'PikPak: see /auth/login',
                 'Google Drive is no longer connected. Reconnect it (couldn\'t fetch token: dial tcp: i/o timeout)'):
        assert worth_retry(ValueError(text))
    for text in ('Invalid Google Drive folder', 'PikPak: Not logged in', 'Google Drive is full or over its quota'):
        assert not worth_retry(ValueError(text))
