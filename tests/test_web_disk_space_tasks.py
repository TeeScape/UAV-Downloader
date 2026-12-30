"""Conversions, enhancements and PikPak pulls do not start on a disk that is almost full."""
import time
from types import SimpleNamespace

import pytest

from uav_downloader.web import converter, disk_forecast, enhance, metrics, pikpak
from uav_downloader.web.drive_target import worth_retry
from uav_downloader.web.history import HistoryLog

GB = 1024 ** 3


@pytest.fixture
def free(monkeypatch):
    def set_free(gb):
        monkeypatch.setattr(metrics.shutil, 'disk_usage', lambda _p: SimpleNamespace(free=int(gb * GB), total=300 * GB, used=0))
    monkeypatch.delenv('UAV_DISK_FLOOR_GB', raising=False)
    set_free(2.9)
    return set_free


def _ended(runner):
    deadline = time.monotonic() + 10
    while runner._worker_busy_locked() and time.monotonic() < deadline:
        time.sleep(0.01)
    return runner.snapshot()


def _no_program(*argv, **_kw):
    raise AssertionError(f'started {argv}')


def test_the_reserve_stays_free_on_top_of_what_the_task_needs(free, tmp_path, monkeypatch):
    free(9.8)
    metrics.require_space(tmp_path, 6 * GB)
    with pytest.raises(ValueError, match=r'9\.8 GB free, this needs about 7\.0 GB and 3 GB must stay free') as exc:
        metrics.require_space(tmp_path, 7 * GB)
    assert worth_retry(exc.value)
    monkeypatch.setenv('UAV_DISK_FLOOR_GB', '0')
    metrics.require_space(tmp_path, 700 * GB)


def test_a_disk_that_cannot_be_read_refuses_nothing(tmp_path):
    metrics.require_space(tmp_path / 'gone', 10 ** 18)


@pytest.mark.parametrize('kind', ['convert', 'enhance'])
def test_a_video_task_ends_with_the_reason_and_leaves_no_files(free, tmp_path, monkeypatch, kind):
    (tmp_path / 'v.mp4').write_bytes(b'x' * 10)
    mod = converter if kind == 'convert' else enhance
    if kind == 'convert':
        monkeypatch.setattr(converter, 'probe_streams', lambda _v: {
            'duration_s': 5, 'video_codec': 'h264', 'audio_codec': 'aac', 'vcodec': 'h264', 'acodec': 'aac'})
        runner, preset = converter.ConvertRunner(tmp_path), 'mp4_smart'
    else:
        runner, preset = enhance.EnhanceRunner(tmp_path), 'demosaic_hq'
        monkeypatch.setattr(enhance, 'lada_bin', lambda: '/fake/lada-run')
    monkeypatch.setattr(mod.subprocess, 'Popen', _no_program)
    runner.enqueue('v.mp4', preset)
    state = _ended(runner)
    assert state['status'] == 'failed' and 'Not enough disk space' in state['error']
    assert [p.name for p in tmp_path.iterdir()] == ['v.mp4']


def test_a_pikpak_pull_waits_and_tries_again(free, tmp_path, monkeypatch):
    monkeypatch.setattr(pikpak, 'get_info', lambda fid: {
        'id': fid, 'name': 'v.mp4', 'kind': 'file', 'size': 5, 'mime': 'video/mp4'})
    monkeypatch.setattr(pikpak.subprocess, 'Popen', _no_program)
    root = tmp_path / 'media'
    root.mkdir()
    runner = pikpak.PikPakPullRunner(root, None, history=HistoryLog(tmp_path / 'state'))
    runner.enqueue('f1')
    state = _ended(runner)
    assert 'Not enough disk space' in state['error'] and 'trying again in' in state['error']
    assert len(runner._waiting) == 1
    runner.close()
    runner._retry_timer.cancel()


def test_the_alerts_say_how_much_the_downloads_use(free, tmp_path):
    (tmp_path / 'v.mp4').write_bytes(b'x' * 200_000_000)
    sent = []
    notifier = SimpleNamespace(notify=lambda *a: sent.append(a[2]))
    metrics._last_disk_alert_at = 0.0
    metrics.check_disk_alert({'disk_warning': True, 'disk_free': GB, 'disk_used_pct': 99}, notifier, tmp_path)
    metrics._last_disk_alert_at = 0.0
    fc = disk_forecast.DiskForecast(tmp_path / 'state', tmp_path, notifier=notifier, autostart=False)
    fc._maybe_alert({'full_in_hours': 4, 'growth_bytes_per_day': 6e10}, 1000.0)
    assert len(sent) == 2 and all('Downloads here use 0.2 GB' in text for text in sent)
