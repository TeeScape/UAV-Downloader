import threading
import time

import pytest

from uav_downloader.web.queue import QueueManager, validate_job

URL = 'https://jable.tv/videos/abc-123/'


def test_validate_start_at_bounds():
    assert validate_job({'url': URL})['start_at'] == 0
    assert validate_job({'url': URL, 'start_at': time.time() - 10})['start_at'] == 0
    future = time.time() + 3600
    assert validate_job({'url': URL, 'start_at': future})['start_at'] == pytest.approx(future)
    for bad in (-1, 'x', float('nan'), time.time() + 8 * 86400):
        with pytest.raises(ValueError):
            validate_job({'url': URL, 'start_at': bad})


def _queue(tmp_path, ran):
    def runner(job, root, cancel, progress):
        ran.append(job['url'])
        return True
    return QueueManager(tmp_path / 'dl', tmp_path / 'st', runner=runner, autostart=True, retry_delays=())


def _wait(pred, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


def test_scheduled_job_waits_then_runs(tmp_path):
    (tmp_path / 'dl').mkdir(); (tmp_path / 'st').mkdir()
    ran = []
    q = _queue(tmp_path, ran)
    try:
        jobs = q.add([{'url': URL, 'start_at': time.time() + 0.6}])
        assert jobs[0]['logs'] == ['scheduled']
        time.sleep(0.3)
        assert ran == []
        assert _wait(lambda: ran == [URL])
    finally:
        q.close()


def test_start_now_and_persistence(tmp_path):
    (tmp_path / 'dl').mkdir(); (tmp_path / 'st').mkdir()
    ran = []
    q = _queue(tmp_path, ran)
    try:
        job = q.add([{'url': URL, 'start_at': time.time() + 3600}])[0]
        time.sleep(0.2)
        assert ran == []
        q.close()
        q2 = _queue(tmp_path, ran)
        snap = q2.snapshot()['jobs'][0]
        assert snap['status'] == 'pending' and snap['start_at'] > time.time()
        q2.start_now(job['id'])
        assert _wait(lambda: ran == [URL])
        with pytest.raises(ValueError):
            q2.start_now(job['id'])
        q2.close()
    finally:
        q.close()


def test_pipeline_settings_survive_restart(tmp_path):
    (tmp_path / 'dl').mkdir(); (tmp_path / 'st').mkdir()
    ran = []
    q = _queue(tmp_path, ran)
    raw = {'url': URL, 'start_at': time.time() + 3600, 'subtitle_mode': 'th',
           'organize_by_actress': True, 'delete_after_export': True}
    q.add([raw])
    q.close()
    q2 = _queue(tmp_path, ran)
    try:
        job = q2.snapshot()['jobs'][0]
        assert job['subtitle_mode'] == 'th'
        assert job['organize_by_actress'] is True
        assert job['delete_after_export'] is True
    finally:
        q2.close()
