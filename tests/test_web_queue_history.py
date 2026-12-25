"""History rows written when a download finishes."""
import time

import pytest

from uav_downloader.web.history import HistoryLog
from uav_downloader.web.queue import QueueManager

URL = 'https://missav.ws/th/vid-01'


def _run(tmp_path, runner):
    history = HistoryLog(tmp_path / 'state')
    root = tmp_path / 'media'
    root.mkdir()
    manager = QueueManager(root, tmp_path / 'state', runner=runner,
                           disk_floor_bytes=0, retry_delays=())
    manager._history = history
    try:
        manager.add([{'url': URL}])
        deadline = time.monotonic() + 5
        while not history.count() and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        manager.close()
    entry, = history.list()
    return entry


def test_completed_download_logs_file_size_and_source(tmp_path):
    def runner(job, root, cancel, progress):
        (root / 'Mio').mkdir()
        (root / 'Mio' / 'VID-01.mp4').write_bytes(b'x' * 1234)
        progress(100, 100, 0, 'output:Mio/VID-01.mp4')
        return True

    entry = _run(tmp_path, runner)
    assert (entry['status'], entry['name'], entry['size']) == ('completed', 'Mio/VID-01.mp4', 1234)
    assert entry['detail'].startswith('highest') and URL in entry['detail']


@pytest.mark.parametrize('output, name', [('output:gone.mp4', 'gone.mp4'), (None, URL)])
def test_completed_download_without_a_readable_file_still_logs(tmp_path, output, name):
    def runner(job, root, cancel, progress):
        if output:
            progress(100, 100, 0, output)
        return True

    entry = _run(tmp_path, runner)
    assert (entry['status'], entry['name'], entry['size']) == ('completed', name, 0)


def test_failed_download_keeps_the_url_and_reason(tmp_path):
    entry = _run(tmp_path, lambda *args: False)
    assert (entry['status'], entry['name'], entry['detail'], entry['size']) == (
        'failed', URL, 'failed', 0)
