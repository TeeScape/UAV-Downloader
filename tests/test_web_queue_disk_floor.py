"""Download queue holds new starts while free disk space is under the floor."""
import time

import pytest

from uav_downloader.web import queue as queue_mod
from uav_downloader.web.queue import QueueManager, _parse_disk_floor

URL = 'https://jable.tv/videos/test-123/'
GB = 1024 ** 3


def wait_for(predicate, timeout=4):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if predicate():
            return
        time.sleep(.01)
    assert predicate()


def test_low_disk_holds_pending_jobs_and_resumes_on_its_own(tmp_path, monkeypatch):
    monkeypatch.setattr(queue_mod, 'DISK_RECHECK_SECONDS', 0.05)
    free = {'bytes': 2 * GB}
    calls, alerts = [], []

    def runner(job, *args):
        calls.append(job['id'])
        return True

    q = QueueManager(tmp_path / 'dl', tmp_path / 'st', runner=runner,
                     disk_floor_bytes=10 * GB, free_space=lambda: free['bytes'],
                     on_disk_wait=lambda f, fl: alerts.append((f, fl)))
    try:
        q.add([{'url': URL}])
        wait_for(lambda: q.snapshot()['disk_wait'] is not None)
        time.sleep(0.2)  # several rechecks while still low
        snap = q.snapshot()
        assert calls == []
        assert snap['jobs'][0]['status'] == 'pending'
        assert not snap['halted']
        assert snap['disk_wait'] == {'free_bytes': 2 * GB, 'floor_bytes': 10 * GB}
        assert alerts == [(2 * GB, 10 * GB)]  # alert once per hold, not every recheck

        free['bytes'] = 50 * GB
        wait_for(lambda: q.snapshot()['jobs'][0]['status'] == 'completed')
        assert len(calls) == 1
        assert q.snapshot()['disk_wait'] is None
    finally:
        q.close()


def test_unknown_free_space_and_disabled_floor_never_block(tmp_path):
    def broken():
        raise OSError('statvfs failed')

    cases = ({'disk_floor_bytes': 10 * GB, 'free_space': broken},
             {'disk_floor_bytes': 0, 'free_space': lambda: 0})
    for i, kwargs in enumerate(cases):
        done = []
        q = QueueManager(tmp_path / 'dl', tmp_path / f'st{i}',
                         runner=lambda job, *a: done.append(job['id']) or True, **kwargs)
        try:
            q.add([{'url': URL}])
            wait_for(lambda: done)
            assert q.snapshot()['disk_wait'] is None
        finally:
            q.close()


def test_alert_failure_does_not_stop_the_queue(tmp_path, monkeypatch):
    monkeypatch.setattr(queue_mod, 'DISK_RECHECK_SECONDS', 0.05)
    free = {'bytes': 0}

    def bad_alert(*_):
        raise RuntimeError('webhook down')

    done = []
    q = QueueManager(tmp_path / 'dl', tmp_path / 'st', runner=lambda job, *a: done.append(1) or True,
                     disk_floor_bytes=GB, free_space=lambda: free['bytes'], on_disk_wait=bad_alert)
    try:
        q.add([{'url': URL}])
        wait_for(lambda: q.snapshot()['disk_wait'] is not None)
        free['bytes'] = 2 * GB
        wait_for(lambda: done)
    finally:
        q.close()


def test_hold_clears_when_the_waiting_job_is_cancelled(tmp_path, monkeypatch):
    monkeypatch.setattr(queue_mod, 'DISK_RECHECK_SECONDS', 0.05)
    q = QueueManager(tmp_path / 'dl', tmp_path / 'st', runner=lambda job, *a: True,
                     disk_floor_bytes=GB, free_space=lambda: 0)
    try:
        q.add([{'url': URL}])
        wait_for(lambda: q.snapshot()['disk_wait'] is not None)
        q.cancel(q.snapshot()['jobs'][0]['id'])
        wait_for(lambda: q.snapshot()['disk_wait'] is None)
    finally:
        q.close()


@pytest.mark.parametrize('raw, expected_gb', [
    ('', 10), ('0', 0), ('25', 25), ('2.5', 2.5), ('-1', 10), ('nan', 10), ('lots', 10),
])
def test_disk_floor_env(monkeypatch, raw, expected_gb):
    monkeypatch.setenv('UAV_DISK_FLOOR_GB', raw)
    assert _parse_disk_floor() == int(expected_gb * GB)
