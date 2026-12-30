"""Films whose name is close to the 255-byte limit can still be enhanced, muxed and exported."""
import shutil
import subprocess
import time

import pytest

from uav_downloader.web import converter, enhance
from uav_downloader.web.library import fit_stem, output_path
from uav_downloader.web.runner_pause import MuxStep

THAI = 'IPZ-744-UNCENSORED-LEAK ' + 'การฟื้นฟู' * 8   # 240 bytes, as the downloader leaves them
ASCII = 'IPZ-744 ' + 'x' * 238                       # 246: also too long on macOS, which counts characters


def _size(name):
    return len(name.encode())


@pytest.mark.parametrize('stem', [THAI, ASCII])
def test_a_long_name_leaves_room_for_the_tags_and_companion_files(tmp_path, stem):
    video = tmp_path / f'{stem}.mp4'
    first = output_path(video, '.demosaic-hq', '.mp4')
    second = output_path(first, '.softsub', '.mp4')
    assert first.name.startswith('IPZ-744') and first.name.endswith('.demosaic-hq.mp4')
    assert second.name.endswith('.demosaic-hq.softsub.mp4')  # the first tag is not cut off
    for out in (first, second):
        assert '�' not in out.name and _size(out.stem + '_1798311949.uav-subtitles.json') <= 255


def test_a_normal_name_is_not_changed(tmp_path):
    stem = 'SSIS-001 ชื่อเรื่อง vol.2'
    assert output_path(tmp_path / f'{stem}.mp4', '.clean', '.mp4').name == f'{stem}.clean.mp4'
    assert fit_stem(THAI[:200], 4) == THAI[:200]


def test_two_films_that_shorten_to_the_same_name_do_not_overwrite(tmp_path):
    first = output_path(tmp_path / f'{ASCII}a.mp4', '.clean', '.mp4')
    first.write_bytes(b'x')
    second = output_path(tmp_path / f'{ASCII}b.mp4', '.clean', '.mp4')
    assert second != first and not second.exists()


class Recorder:
    def __init__(self):
        self.calls = []

    def enqueue(self, *args, **kw):
        self.calls.append((args, kw))

    def notify(self, *args):
        self.calls.append(args)

    def record(self, kind, status, name, **_kw):
        self.calls.append((kind, status, name))


def _wait(check):
    deadline = time.monotonic() + 30
    while not check() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert check()


@pytest.mark.skipif(not (shutil.which('ffmpeg') and shutil.which('ffprobe')), reason='needs ffmpeg')
def test_a_long_named_film_goes_through_enhance_and_mux(tmp_path):
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=10:duration=1',
                    '-pix_fmt', 'yuv420p', str(tmp_path / 'a.mp4')], check=True)
    (tmp_path / 'a.mp4').rename(tmp_path / f'{ASCII}.mp4')
    (tmp_path / f'{ASCII}.th.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\nhi\n', encoding='utf-8')
    export = Recorder()
    convert = converter.ConvertRunner(tmp_path, export_runner=export)
    runner = enhance.EnhanceRunner(tmp_path)
    runner.enqueue(f'{ASCII}.mp4', 'remove_watermark', options={'delogo_boxes': [{'x': .1, 'y': .1, 'w': .2, 'h': .2}]},
                   on_complete=MuxStep(convert, 'mux_softsub', 'gdrive', True))
    _wait(lambda: export.calls or runner.snapshot()['status'] == 'failed')
    (rel, _dest), _kw = export.calls[0]
    assert rel.endswith('.clean.softsub.mp4') and (tmp_path / rel).stat().st_size > 0
    assert (tmp_path / rel.replace('.mp4', '.th.srt')).is_file()


@pytest.mark.parametrize('cls, preset, kind', [
    (enhance.EnhanceRunner, 'demosaic_hq', 'enhance'), (converter.ConvertRunner, 'mp4_smart', 'convert')])
def test_an_unexpected_crash_sends_an_alert_and_a_history_row(tmp_path, monkeypatch, cls, preset, kind):
    monkeypatch.setattr(shutil, 'which', lambda name, **_kw: '/usr/bin/' + name)
    (tmp_path / 'v.mp4').write_bytes(b'x')

    def crash(self, *_a, **_k):
        raise OSError('boom')
    monkeypatch.setattr(cls, '_run_one', crash)
    alerts, history = Recorder(), Recorder()
    r = cls(tmp_path, notifier=alerts, history=history)
    if kind == 'enhance':
        with r._lock:
            r._start_locked((tmp_path / 'v.mp4', 'v.mp4', preset, False, {}, None))
    else:
        r.enqueue('v.mp4', preset)
    _wait(lambda: history.calls)
    assert history.calls == [(kind, 'failed', 'v.mp4')]
    assert alerts.calls[0][0] == 'failed' and preset in alerts.calls[0][1] and 'v.mp4: Internal error' in alerts.calls[0][2]


def test_a_cut_xhamster_name_keeps_its_id(tmp_path):
    from uav_downloader.web.queue import owned_keys
    for vid in ('xhML0Gw', '1234567'):
        video = tmp_path / (THAI + f' {vid}.mp4')
        first = output_path(video, '.demosaic-hq', '.mp4')
        for out in (first, output_path(first, '.softsub', '.mp4')):
            assert (vid, False) in owned_keys(out.name) and len(out.name.encode()) <= 255
