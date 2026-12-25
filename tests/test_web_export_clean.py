"""Freeing local disk after a cloud export."""
import threading
import time
from pathlib import Path

import pytest

from uav_downloader.web import converter
from uav_downloader.web.history import HistoryLog
from uav_downloader.web.tasks import TaskBoard

STATIC = Path(converter.__file__).parent / 'static'


class Lane:
    def __init__(self, queue=(), state=None):
        self._lock = threading.RLock()
        self._queue = list(queue)
        self._state = state or {'status': 'idle'}


@pytest.mark.parametrize('subtitle, expected', [
    (Lane(), False),
    (Lane([(None, 'a.mp4', 'th', 'auto', 'auto')]), True),
    (Lane(state={'status': 'running', 'path': 'a.mp4'}), True),
    (Lane(state={'status': 'completed', 'path': 'a.mp4'}), False),
    (Lane([(None, 'other.mp4', 'th', 'auto', 'auto')]), False),
])
def test_board_uses(subtitle, expected):
    export = Lane(state={'status': 'running', 'path': 'a.mp4'})
    board = TaskBoard({'subtitle': subtitle, 'export': export})
    assert board.uses('a.mp4', ignore='export') is expected
    assert board.uses('a.mp4') is True


def _export(tmp_path, monkeypatch, *, in_use=False, fail=False):
    root = tmp_path / 'media'
    root.mkdir()
    (root / 'a.mp4').write_bytes(b'x' * 321)
    (root / 'a.th.srt').write_text('1\n', encoding='utf-8')
    monkeypatch.setattr(converter, 'gdrive_available', lambda fresh=False: True)

    def upload(src, folder, **_kw):
        if fail:
            raise ValueError('Google Drive upload failed: quota')

    monkeypatch.setattr(converter, '_upload_file_to_gdrive', upload)
    history = HistoryLog(tmp_path / 'state')
    runner = converter.CloudExportRunner(root, history=history)
    runner.in_use = lambda rel: in_use
    runner.enqueue('a.mp4', 'gdrive', delete_after_export=True)
    deadline = time.monotonic() + 5
    while not history.count() and time.monotonic() < deadline:
        time.sleep(0.01)
    return sorted(p.name for p in root.iterdir()), runner.snapshot(), history.list()[0]


def test_clean_removes_video_and_subtitles_and_logs_size(tmp_path, monkeypatch):
    left, state, row = _export(tmp_path, monkeypatch)
    assert left == [] and state['deleted_local'] is True and state['kept_in_use'] is False
    assert row['size'] == 321 and 'local cleaned' in row['detail']


def test_clean_keeps_a_file_another_task_needs(tmp_path, monkeypatch):
    left, state, row = _export(tmp_path, monkeypatch, in_use=True)
    assert left == ['a.mp4', 'a.th.srt']
    assert state['status'] == 'completed' and state['kept_in_use'] is True
    assert state['deleted_local'] is False and 'local kept' in row['detail']


def test_failed_upload_keeps_local_files(tmp_path, monkeypatch):
    left, state, _ = _export(tmp_path, monkeypatch, fail=True)
    assert left == ['a.mp4', 'a.th.srt'] and state['status'] == 'failed'


def test_batch_clean_is_opt_in_and_confirmed():
    html = (STATIC / 'index.html').read_text(encoding='utf-8')
    assert '<input id="lib-b-clean" type="checkbox">' in html  # not checked by default
    script = (STATIC / 'js' / 'library.js').read_text(encoding='utf-8')
    handler = script.split('$("lib-b-cloud").onclick', 1)[1].split('$("lib-b-del")', 1)[0]
    assert handler.index('confirm(') < handler.index('delete_after_export: clean')
