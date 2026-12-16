import io
import threading
import time

from uav_downloader.web import pikpak


class FakeProc:
    def __init__(self, argv, lines, rc=0):
        self.argv = argv
        self.stderr = io.StringIO(''.join(l + '\n' for l in lines))
        self.returncode = None
        self._rc = rc

    def wait(self, timeout=None):
        self.returncode = self._rc
        return self._rc

    def poll(self):
        return self.returncode

    def terminate(self):
        self._rc = -15


def _runner(tmp_path, monkeypatch, *, rc=0, url='https://dl.mypikpak.com/x?sig=secret'):
    calls = {}
    monkeypatch.setattr(pikpak, 'get_info', lambda fid: {'id': fid, 'name': 'Clip A.mkv', 'kind': 'file', 'size': 1000, 'mime': 'video/x-matroska'})
    monkeypatch.setattr(pikpak, 'run_cli', lambda *a, **k: 'Download URL:\n' + url + '\n')

    def popen(argv, **kw):
        calls['argv'] = argv
        return FakeProc(argv, ['Transferred: 500 B / 1000 B, 50%', 'Transferred: 1000 B / 1000 B, 100%'] if rc == 0 else ['ERROR : quota exceeded ' + url], rc)
    monkeypatch.setattr(pikpak.subprocess, 'Popen', popen)
    from uav_downloader.web import converter
    monkeypatch.setattr(converter, 'gdrive_remote', lambda: 'gdrive')
    monkeypatch.setattr(converter, 'rclone_bin', lambda: 'rclone')
    hist = []
    r = pikpak.PikPakPullRunner(tmp_path, None)
    r._history = type('H', (), {'record': lambda self, *a, **k: hist.append((a, k))})()
    return r, calls, hist


def _wait_done(r):
    for _ in range(100):
        if r.snapshot().get('status') != 'running':
            return r.snapshot()
        time.sleep(0.02)
    return r.snapshot()


def test_direct_streams_without_local_file(tmp_path, monkeypatch):
    r, calls, hist = _runner(tmp_path, monkeypatch)
    r.enqueue('abc123', direct_gdrive=True, subtitle_mode='th', convert_preset='mp4_smart', export_folder='From PikPak')
    snap = _wait_done(r)
    assert snap['status'] == 'completed' and snap['percent'] == 100
    assert calls['argv'][:2] == ['rclone', 'copyurl']
    assert calls['argv'][3] == 'gdrive:From PikPak/Clip A.mkv'
    assert list(tmp_path.iterdir()) == []            # nothing written locally
    assert hist and hist[0][0][1] == 'completed'


def test_direct_failure_hides_signed_url(tmp_path, monkeypatch):
    r, calls, hist = _runner(tmp_path, monkeypatch, rc=1)
    r.enqueue('abc123', direct_gdrive=True)
    snap = _wait_done(r)
    assert snap['status'] == 'failed'
    assert 'sig=secret' not in snap['error'] and '<link>' in snap['error']
