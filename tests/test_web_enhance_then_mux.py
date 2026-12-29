"""Auto enhance and Auto mux together: enhance first, then mux, then export."""
import shutil
import subprocess
import time

import pytest

from uav_downloader.web import converter, enhance, notify
from uav_downloader.web.queue import QueueManager
from uav_downloader.web.runner_pause import ExportStep, MuxStep
from uav_downloader.web.server import make_server
from uav_downloader.web.task_store import TaskStore

URL = 'https://jable.tv/videos/abc-123/'
JOB = {'url': URL, 'output_path': 'v.mp4', 'auto_enhance': 'demosaic_hq', 'auto_mux': 'softsub',
       'auto_export': 'gdrive', 'delete_after_export': True}


class Recorder:
    def __init__(self):
        self.calls = []

    def enqueue(self, *args, **kw):
        self.calls.append((args, kw))


@pytest.fixture
def finish(tmp_path, monkeypatch):
    """Finish a download; returns the queued enhance steps and the alerts."""
    steps, sent = [], []
    monkeypatch.setattr(enhance.EnhanceRunner, 'enqueue', lambda self, *a, **k: steps.append(k['on_complete']))
    monkeypatch.setattr(notify.WebhookNotifier, 'notify', lambda self, *args: sent.append(args))
    q = QueueManager(tmp_path / 'out', tmp_path / 'state', autostart=False)
    server = make_server('127.0.0.1', 0, 'test-only-Z9k2W5m8P3r6D1v4J7x0N2c5', q)
    yield lambda **job: (q._on_job_complete({**JOB, **job}), steps, sent)[1:]
    server.server_close()
    q.close()


@pytest.mark.parametrize('mux, preset', [('softsub', 'mux_softsub'), ('hardsub', 'burn_hardsub')])
def test_the_mux_follows_the_enhance_and_exports_the_result(finish, mux, preset):
    (step,), _ = finish(auto_mux=mux)
    assert isinstance(step, MuxStep)
    assert step.spec == {'mux': preset, 'dest': 'gdrive', 'delete_after': True, 'folder': ''}


def test_mux_works_without_an_export(finish):
    (step,), _ = finish(auto_export='none')
    assert step.spec['dest'] == 'none'


def test_enhance_alone_still_exports_directly(finish):
    (step,), _ = finish(auto_mux='none')
    assert isinstance(step, ExportStep)


def test_failed_subtitles_stop_after_the_enhance(finish):
    steps, _ = finish(subtitle_error='boom')
    assert steps == [None]


def test_a_step_that_cannot_start_sends_an_alert(finish):
    _, sent = finish(auto_enhance='none', output_path='gone.mp4')
    assert [s[:2] for s in sent] == [('failed', 'Downloaded, but the next step did not start')]


def test_the_mux_step_survives_a_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, 'which', lambda name, **_kw: '/usr/bin/' + name)
    (tmp_path / 'v.mp4').write_bytes(b'x')
    convert, runners = Recorder(), []
    for _ in range(2):
        r = enhance.EnhanceRunner(tmp_path, task_store=TaskStore(tmp_path / 'state'))
        r.convert_runner = convert
        r.pause()
        runners.append(r)
    box = {'delogo_boxes': [{'x': .1, 'y': .1, 'w': .2, 'h': .2}]}
    runners[0].enqueue('v.mp4', 'remove_watermark', options=box, on_complete=MuxStep(convert, 'mux_softsub', 'both', True))
    runners[1]._task_store = TaskStore(tmp_path / 'state')
    runners[1].restore()
    runners[1]._queue[0][5]('v.out.mp4')
    assert convert.calls == [(('v.out.mp4', 'mux_softsub'), {
        'export_dest': 'both', 'export_folder': '', 'delete_after_export': True, 'delete_source_after_export': True})]


def _wait(check):
    deadline = time.monotonic() + 30
    while not check() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert check()


@pytest.mark.skipif(not (shutil.which('ffmpeg') and shutil.which('ffprobe')), reason='needs ffmpeg')
@pytest.mark.parametrize('with_subtitle', [True, False])
def test_real_files_go_through_enhance_mux_and_export(tmp_path, with_subtitle):
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=10:duration=2',
                    '-pix_fmt', 'yuv420p', str(tmp_path / 'v.mp4')], check=True)
    if with_subtitle:
        (tmp_path / 'v.th.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\nสวัสดี\n', encoding='utf-8')
    sent = []
    alerts = type('N', (), {'notify': lambda self, *a: sent.append(a)})()
    export = Recorder()
    convert = converter.ConvertRunner(tmp_path, export_runner=export)
    runner = enhance.EnhanceRunner(tmp_path, notifier=alerts)
    runner.enqueue('v.mp4', 'remove_watermark', options={'delogo_boxes': [{'x': .1, 'y': .1, 'w': .2, 'h': .2}]},
                   on_complete=MuxStep(convert, 'mux_softsub', 'gdrive', True))
    if not with_subtitle:
        _wait(lambda: sent)
        assert 'next step failed' in sent[0][1] and 'No .srt subtitle found' in sent[0][2]
        assert not export.calls and (tmp_path / runner.snapshot()['output']).is_file()
        return
    _wait(lambda: export.calls)
    (rel, dest), kw = export.calls[0]
    assert dest == 'gdrive' and kw['delete_after_export'] is True and rel.endswith('.softsub.mp4')
    assert kw['also_delete'] == runner.snapshot()['output']
    kinds = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type', '-of', 'csv=p=0',
                            str(tmp_path / rel)], capture_output=True, text=True, check=True).stdout.split()
    assert 'video' in kinds and 'subtitle' in kinds


FILES = ['v.mp4', 'v.th.srt', 'v.clean.mp4', 'v.clean.th.srt', 'v.clean.softsub.mp4', 'v.clean.softsub.th.srt']


@pytest.fixture
def export_muxed(tmp_path, monkeypatch):
    """Export v.clean.softsub.mp4, made from v.clean.mp4; returns the names left on disk."""
    def run(upload=lambda *a, **k: None, extra=(), in_use=lambda rel: False, **kw):
        monkeypatch.setattr(converter, 'gdrive_available', lambda **k: True)
        monkeypatch.setattr(converter, '_upload_file_to_gdrive', upload)
        for name in [*FILES, *extra]:
            (tmp_path / name).write_bytes(b'x')
        r = converter.CloudExportRunner(tmp_path)
        r.in_use = in_use
        r.enqueue('v.clean.softsub.mp4', 'gdrive', **{'delete_after_export': True, 'also_delete': 'v.clean.mp4', **kw})
        _wait(lambda: r.snapshot()['status'] in ('completed', 'failed'))
        return {p.name for p in tmp_path.iterdir()}
    return run


def test_the_enhanced_file_is_deleted_after_the_export(export_muxed):
    assert export_muxed() == {'v.mp4', 'v.th.srt'}


def test_a_failed_export_keeps_every_file(export_muxed):
    def fail(*_a, **_k):
        raise ValueError('no quota')
    assert export_muxed(upload=fail) == set(FILES)


def test_the_enhanced_file_stays_while_another_task_uses_it(export_muxed):
    assert export_muxed(in_use=lambda rel: rel == 'v.clean.mp4') == set(FILES[:4])


def test_a_second_video_with_the_same_name_keeps_the_subtitles(export_muxed):
    assert export_muxed(extra=['v.clean.mkv']) == {'v.mp4', 'v.th.srt', 'v.clean.mkv', 'v.clean.th.srt'}


def test_an_export_that_keeps_local_files_deletes_nothing(export_muxed):
    assert export_muxed(delete_after_export=False) == set(FILES)


def test_the_cleanup_survives_a_restart_and_old_saved_tasks_still_load(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, 'which', lambda name, **_kw: '/usr/bin/' + name)
    monkeypatch.setattr(converter, 'gdrive_available', lambda **k: True)
    for name in FILES:
        (tmp_path / name).write_bytes(b'x')
    for cls, args, key, value in (
        (converter.ConvertRunner, ('v.clean.mp4', 'mux_softsub'), 'delete_source_after_export', True),
        (converter.CloudExportRunner, ('v.clean.softsub.mp4', 'gdrive'), 'also_delete', 'v.clean.mp4'),
    ):
        r = cls(tmp_path)
        r.pause()
        r.enqueue(*args, **{key: value})
        saved = r._save_item(r._queue[0])
        r._restore_item(saved)
        assert r._queue[1][key] == value
        del saved[key]  # written by the version before this one
        r._restore_item(saved)
        assert not r._queue[2][key]
