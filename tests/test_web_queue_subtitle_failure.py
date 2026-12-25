"""A subtitle failure after a finished download must not fail or repeat the download."""
import json
import time

from uav_downloader import sites
from uav_downloader.subtitles import engine
from uav_downloader.web import converter, notify
from uav_downloader.web.queue import QueueManager
from uav_downloader.web.server import make_server

URL = 'https://jable.tv/videos/test-123/'


class FakeSite:
    def __init__(self, root):
        self._dest_folder = self._temp_folder = str(root)
        self.path = root / 'video.mp4'

    def is_url_vaildate(self):
        return True

    def start_download(self):
        self.path.write_bytes(b'video')
        return True

    def cancel_download(self, cleanup=False):
        pass

    def _get_video_savename(self):
        return str(self.path)

    def source_subtitle_evidence(self):
        return ()


class History:
    def __init__(self):
        self.rows = []

    def record(self, kind, status, name, *, detail='', size=0):
        self.rows.append((kind, status, name, detail))


def run(tmp_path, monkeypatch, failure):
    root = tmp_path / 'out'
    root.mkdir()
    monkeypatch.setattr(sites, 'CreateSite', lambda *a, **k: FakeSite(root.resolve()))

    def fail(*_a, **_k):
        raise failure

    monkeypatch.setattr(engine, 'generate_subtitles', fail)
    done = []
    q = QueueManager(root, tmp_path / 'state', retry_delays=(60,), on_job_complete=done.append,
                     autostart=False, disk_floor_bytes=0)
    q._history = History()
    q.add([{'url': URL, 'subtitle_mode': 'th', 'auto_export': 'gdrive', 'delete_after_export': True}])
    q.start()
    deadline = time.time() + 10
    while time.time() < deadline:
        job = q.snapshot()['jobs'][0]
        if job['status'] in {'completed', 'failed'} and (done or job['status'] == 'failed'):
            break
        time.sleep(0.02)
    snap = q.snapshot()
    q.close()
    return snap, done, q._history.rows


def test_subtitle_error_keeps_the_download_completed_and_the_local_file(tmp_path, monkeypatch):
    snap, done, rows = run(tmp_path, monkeypatch, engine.SubtitleError(engine.THAI_NEEDS_LLM))
    job = snap['jobs'][0]
    assert job['status'] == 'completed' and job['next_retry_at'] == 0
    assert job['done'] == job['total'] == 100
    assert any(line.startswith('Subtitles failed: ' + engine.THAI_NEEDS_LLM) for line in job['logs'])
    assert done[0]['auto_export'] == 'gdrive' and done[0]['delete_after_export'] is False
    assert done[0]['subtitle_error'].startswith(engine.THAI_NEEDS_LLM)
    assert job['delete_after_export'] is True  # the saved setting is untouched
    assert rows[0][:3] == ('download', 'completed', 'video.mp4')
    assert rows[1][:3] == ('subtitle', 'failed', 'video.mp4')


def test_unexpected_error_text_is_not_shown(tmp_path, monkeypatch):
    snap, done, rows = run(tmp_path, monkeypatch, RuntimeError('https://host/x?token=SECRETVALUE'))
    assert snap['jobs'][0]['status'] == 'completed'
    assert 'SECRETVALUE' not in json.dumps([snap, done, rows])
    assert done[0]['subtitle_error'].startswith('RuntimeError (ref ')


def test_storage_failure_still_halts_the_queue(tmp_path, monkeypatch):
    snap, done, _ = run(tmp_path, monkeypatch,
                        engine.SubtitleStorageError('disk full', str(tmp_path / 'x.srt')))
    assert snap['halted'] is True and snap['jobs'][0]['status'] == 'failed' and not done


def test_cancellation_is_not_turned_into_a_warning(tmp_path, monkeypatch):
    snap, done, rows = run(tmp_path, monkeypatch, engine.SubtitleCancelled('stop'))
    assert snap['jobs'][0]['status'] == 'failed' and not done
    assert not any(row[0] == 'subtitle' for row in rows)


def test_completion_sends_a_subtitle_alert(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(notify.WebhookNotifier, 'notify', lambda self, *args: sent.append(args))
    q = QueueManager(tmp_path / 'out', tmp_path / 'state', autostart=False)
    server = make_server('127.0.0.1', 0, 'test-only-Z9k2W5m8P3r6D1v4J7x0N2c5', q)
    try:
        q._on_job_complete({'url': URL, 'subtitle_mode': 'th', 'subtitle_error': 'boom'})
    finally:
        server.server_close()
        q.close()
    assert ('failed', 'AI Subtitle (th) failed', f'{URL}: boom') in sent


def test_failed_subtitles_are_not_muxed_with_a_leftover_track(tmp_path, monkeypatch):
    muxed, exported = [], []
    monkeypatch.setattr(converter.ConvertRunner, 'enqueue', lambda self, *a, **k: muxed.append(a))
    monkeypatch.setattr(converter.CloudExportRunner, 'enqueue', lambda self, *a, **k: exported.append(a))
    q = QueueManager(tmp_path / 'out', tmp_path / 'state', autostart=False)
    server = make_server('127.0.0.1', 0, 'test-only-Z9k2W5m8P3r6D1v4J7x0N2c5', q)
    job = {'url': URL, 'output_path': 'video.mp4', 'subtitle_mode': 'th',
           'auto_mux': 'burn_hardsub', 'auto_export': 'gdrive'}
    try:
        q._on_job_complete({**job, 'subtitle_error': 'boom'})
        assert not muxed and not exported
        q._on_job_complete(job)
        assert muxed == [('video.mp4', 'burn_hardsub')]
    finally:
        server.server_close()
        q.close()
