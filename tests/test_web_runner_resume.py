"""Convert, enhance, PikPak and subtitle queues survive a service restart."""
import shutil
import threading
import time
from types import SimpleNamespace

import pytest

from uav_downloader.web import converter, enhance, library, pikpak
from uav_downloader.web.history import HistoryLog
from uav_downloader.web.runner_pause import ExportStep, ResumableRunner
from uav_downloader.web.task_store import TaskStore


def _wait(check):
    deadline = time.monotonic() + 5
    while not check() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert check()


class Export:
    def __init__(self):
        self.calls = []

    def enqueue(self, rel, dest, **kw):
        self.calls.append((rel, dest, kw))


@pytest.fixture
def root(tmp_path, monkeypatch):
    media = tmp_path / 'media'
    media.mkdir()
    for name in ('a.mp4', 'b.mp4'):
        (media / name).write_bytes(b'x')
    (media / 'a.th.srt').write_text('1\n', encoding='utf-8')
    monkeypatch.setattr(ResumableRunner, 'STOP_GRACE', 0.05)
    monkeypatch.setattr(shutil, 'which', lambda name, **_kw: '/usr/bin/' + name)
    return media


def _store(root):
    return TaskStore(root.parent / 'state')


def _paused(cls, *args, **kw):
    r = cls(*args, **kw)
    r.pause()
    return r


def test_convert_queue_keeps_every_option(root):
    first = _paused(converter.ConvertRunner, root, task_store=_store(root))
    first.enqueue('a.mp4', 'burn_hardsub', font_size=30, export_dest='gdrive', export_folder='Mine',
                  delete_after_export=True)
    first.enqueue('b.mp4', 'trim_lossless', end_time='1:30')
    first.enqueue('b.mp4', 'mp4_smart', delete_source=True, then_subtitle='ja', then_enhance='demosaic_hq')
    second = _paused(converter.ConvertRunner, root, task_store=_store(root))
    second.restore()
    assert second._queue == first._queue and second._queue[0]['sub_path'].name == 'a.th.srt'


def test_convert_restore_removes_the_unfinished_output(root):
    _paused(converter.ConvertRunner, root, task_store=_store(root)).enqueue('a.mp4')
    (root / '.conv_ab12.mp4').write_bytes(b'half')
    _paused(converter.ConvertRunner, root, task_store=_store(root)).restore()
    assert sorted(p.name for p in root.iterdir()) == ['a.mp4', 'a.th.srt', 'b.mp4']


def test_enhance_queue_keeps_options_and_the_export_step(root):
    export = Export()
    first = _paused(enhance.EnhanceRunner, root, task_store=_store(root))
    boxes = [{'x': .1, 'y': .1, 'w': .2, 'h': .2}]
    first.enqueue('a.mp4', 'remove_watermark', options={'delogo_boxes': boxes, 'start_time': '0:05', 'duration': 60},
                  on_complete=ExportStep(export, 'gdrive', 'Mine', True))
    first.enqueue('b.mp4', 'remove_watermark', options={'delogo_boxes': boxes})
    first.enqueue('b.mp4', 'remove_watermark', options={'delogo_boxes': boxes}, preview=True)
    second = _paused(enhance.EnhanceRunner, root, task_store=_store(root))
    second.export_runner = export
    second.restore()
    assert [q[:5] for q in second._queue] == [q[:5] for q in first._queue[:2]]  # previews are not kept
    second._queue[0][5]('a.out.mp4')
    assert export.calls == [('a.out.mp4', 'gdrive', {
        'remote_folder': 'Mine', 'include_subtitles': True, 'delete_after_export': True})]
    assert second._queue[1][5] is None


def test_subtitle_queue_keeps_the_export_step(root):
    export = Export()
    first = _paused(library.LibrarySubtitleRunner, root, task_store=_store(root))
    first.start('a.mp4', 'ja', on_done=ExportStep(export, 'gdrive', '', True, 'a.mp4'))
    first.start('b.mp4', 'th', asr_engine='groq')
    second = _paused(library.LibrarySubtitleRunner, root, task_store=_store(root))
    second.export_runner = export
    second.restore()
    assert second._queue == first._queue
    second._run_after_done('a.mp4')
    assert [c[:2] for c in export.calls] == [('a.mp4', 'gdrive')]


def test_two_subtitle_jobs_for_one_video_export_it_once(root):
    export = Export()
    first = _paused(library.LibrarySubtitleRunner, root, task_store=_store(root))
    first.start('a.mp4', 'ja', on_done=ExportStep(export, 'gdrive', '', True, 'a.mp4'))
    first.start('a.mp4', 'th')
    second = _paused(library.LibrarySubtitleRunner, root, task_store=_store(root))
    second.export_runner = export
    second.restore()
    second._run_after_done('a.mp4')
    assert len(second._queue) == 2 and len(export.calls) == 1


def test_crash_count_is_cleared_when_a_subtitle_job_with_export_ends(root):
    r = _paused(library.LibrarySubtitleRunner, root, task_store=_store(root))
    r.start('a.mp4', 'ja', on_done=ExportStep(Export(), 'gdrive', rel_path='a.mp4'))
    r._current = r._queue.pop()
    r._crashes[r._job_key(r._save_item(r._current))] = 2
    r._run_after_done('a.mp4')
    r._finish_locked()
    assert r._crashes == {}


def _pull(store, root, proc_factory, monkeypatch):
    monkeypatch.setattr(pikpak, 'get_info', lambda fid: {'id': fid, 'kind': 'file', 'name': 'p.mp4', 'mime': 'video/mp4', 'size': 4})
    monkeypatch.setattr(pikpak, 'subprocess', SimpleNamespace(Popen=proc_factory, DEVNULL=None))
    return pikpak.PikPakPullRunner(root, None, task_store=store, history=HistoryLog(root.parent / 'state'))


def test_pikpak_restart_removes_the_cut_off_file(root, monkeypatch):
    die = threading.Event()

    def cut(argv, **_kw):
        (root / 'p.mp4').write_bytes(b'ha')
        return SimpleNamespace(poll=lambda: -15 if die.is_set() else None, returncode=-15)

    first = _pull(_store(root), root, cut, monkeypatch)
    first.enqueue('id1', subtitle_mode='none')
    _wait(lambda: (root / 'p.mp4').exists())
    first.close()
    die.set()
    first._thread.join(5)
    assert _store(root).snapshot()['pikpak'][0]['partial'] == 'p.mp4'

    def whole(argv, **_kw):
        (root / argv[-1].rsplit('/', 1)[-1]).write_bytes(b'full')
        return SimpleNamespace(poll=lambda: 0, returncode=0)

    second = _pull(_store(root), root, whole, monkeypatch)
    second.restore()
    _wait(lambda: _store(root).snapshot() == {})
    assert (root / 'p.mp4').read_bytes() == b'full' and not list(root.glob('p_*.mp4'))
    assert [r['status'] for r in second._history.list()] == ['completed']


def test_partial_path_cannot_delete_outside_the_folder(root, monkeypatch):
    outside = root.parent / 'keep.mp4'
    outside.write_bytes(b'x')
    r = _pull(_store(root), root, lambda *a, **k: SimpleNamespace(poll=lambda: 1, returncode=1), monkeypatch)
    r._restore_item({'id': 'i', 'name': 'p.mp4', 'folder': '', 'size': 1, 'subtitle_mode': 'none',
                     'partial': '../keep.mp4'})
    r._thread.join(5)
    assert outside.exists()


def test_task_that_keeps_crashing_the_service_is_dropped(root):
    """A crash (no SIGTERM) leaves the task marked running; after three it is not started again."""
    history = HistoryLog(root.parent / 'state')
    seen = []

    class Crash(converter.ConvertRunner):
        def _start_locked(self, item):      # the process dies here: nothing after this is saved
            self._current = item
            self._state = {'status': 'running'}
            seen.append(item['rel_path'])

    Crash(root, task_store=_store(root)).enqueue('a.mp4')
    for _ in range(4):
        Crash(root, task_store=_store(root), history=history).restore()
    assert seen == ['a.mp4'] * 3
    assert 'crashed 3 times' in history.list()[0]['detail'] and _store(root).snapshot() == {}


def test_planned_restarts_do_not_count_as_crashes(root):
    class Hold(converter.ConvertRunner):
        def _start_locked(self, item):
            self._current = item
            self._state = {'status': 'running'}

    r = Hold(root, task_store=_store(root))
    r.enqueue('a.mp4')
    for _ in range(5):
        r.close()
        r = Hold(root, task_store=_store(root))
        r.restore()
    assert r._current['rel_path'] == 'a.mp4'
