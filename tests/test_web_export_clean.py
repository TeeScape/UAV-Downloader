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
    monkeypatch.setattr(converter.CloudExportRunner, 'RETRY_DELAYS', ())
    left, state, _ = _export(tmp_path, monkeypatch, fail=True)
    assert left == ['a.mp4', 'a.th.srt'] and state['status'] == 'failed'


def test_batch_clean_is_opt_in_and_confirmed():
    html = (STATIC / 'index.html').read_text(encoding='utf-8')
    assert '<input id="lib-b-clean" type="checkbox">' in html  # not checked by default
    script = (STATIC / 'js' / 'library.js').read_text(encoding='utf-8')
    handler = script.split('$("lib-b-cloud").onclick', 1)[1].split('$("lib-b-del")', 1)[0]
    assert handler.index('confirm(') < handler.index('delete_after_export: clean')


def _export_folder(tmp_path, monkeypatch, names, **options):
    root = tmp_path / 'media'
    root.mkdir()
    for name in names:
        (root / name).write_bytes(b'x')
    sent = []
    monkeypatch.setattr(converter, 'gdrive_available', lambda fresh=False: True)
    monkeypatch.setattr(converter, '_upload_file_to_gdrive', lambda src, folder, **_kw: sent.append(src.name))
    history = HistoryLog(tmp_path / 'state')
    runner = converter.CloudExportRunner(root, history=history)
    runner.enqueue('a.mp4', 'gdrive', **options)
    deadline = time.monotonic() + 5
    while not history.count() and time.monotonic() < deadline:
        time.sleep(0.01)
    return sent, sorted(p.name for p in root.iterdir())


OWN = ['a.info.json', 'a.jpg', 'a.th.srt']
OTHERS = ['a 2.info.json', 'a 2.jpg', 'a 2.mp4']


def test_cover_and_info_go_with_the_video(tmp_path, monkeypatch):
    sent, left = _export_folder(
        tmp_path, monkeypatch, ['a.mp4', '.a.uav_subtitles.json', *OWN, *OTHERS], delete_after_export=True)
    assert sent[0] == 'a.mp4' and sorted(sent[1:]) == OWN  # job notes are not uploaded
    assert left == OTHERS


def test_cover_and_info_stay_without_clean(tmp_path, monkeypatch):
    sent, left = _export_folder(tmp_path, monkeypatch, ['a.mp4', *OWN])
    assert len(sent) == 4 and left == sorted(['a.mp4', *OWN])


def test_shared_cover_and_info_stay_for_the_other_video(tmp_path, monkeypatch):
    _, left = _export_folder(
        tmp_path, monkeypatch, ['a.mp4', 'a.mkv', '.a.uav_subtitles.json', *OWN], delete_after_export=True)
    assert left == sorted(['a.mkv', '.a.uav_subtitles.json', *OWN])
