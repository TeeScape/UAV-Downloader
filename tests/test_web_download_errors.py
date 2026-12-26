"""A failed download must say why, and an alert must follow once auto-retry gives up."""
import threading
import time
from types import SimpleNamespace

import pytest

from uav_downloader import sites
from uav_downloader.sites import av123
from uav_downloader.sites.base import DownloadIncompleteError, MirrorsBlockedError
from uav_downloader.web import notify
from uav_downloader.web.download_errors import download_reason
from uav_downloader.web.queue import QueueManager, run_download, validate_job
from uav_downloader.web.rapidgator import RapidgatorError
from uav_downloader.web.server import make_server

URL = 'https://123av.com/en/v/abc-123'
SECRET = 'https://cdn.example/v.m3u8?token=s3cr3t'


class ReadTimeout(OSError):
    pass


@pytest.mark.parametrize('exc, expected', [
    (MirrorsBlockedError('123AV blocked request (HTTP 403); retry later'), 'blocked this server (HTTP 403)'),
    (MirrorsBlockedError('所有鏡像都被 Cloudflare 阻擋'), 'blocked this server;'),
    (Exception(f'Failed to load 123AV page (HTTP 404): {SECRET}'), 'no such video (HTTP 404)'),
    (RuntimeError('MissAV: HTTP 404/410'), 'no such video (HTTP 404/410)'),
    (RuntimeError('MissAV: HTTP 403/404'), 'refused the request (HTTP 403/404)'),
    (RuntimeError('VOE returned HTTP 429'), 'too many requests (HTTP 429)'),
    (Exception(f'm3u8 取得失敗 (HTTP 502): {SECRET}'), 'having problems (HTTP 502)'),
    (Exception(f'No playable source found on 123AV page: {SECRET}'), 'No playable video'),
    (Exception(f'頁面解析失敗（版面改版或影片不存在）: {SECRET}'), 'No playable video'),
    (ValueError('AES 金鑰取得失敗 (expected a 16-byte AES-128 key)'), 'decryption key'),
    (RuntimeError('MissAV: Network/proxy connection failed; check the app proxy mode'), 'Could not reach the site'),
    (ConnectionError(SECRET), 'Could not reach the site'),
    (ReadTimeout(SECRET), 'did not answer in time'),
    (RapidgatorError('Rapidgator account is not premium'), 'account is not premium'),
    (KeyError(SECRET), 'Unexpected error (KeyError)'),
])
def test_reason_is_specific_and_never_quotes_the_url(exc, expected):
    reason = download_reason(exc)
    assert expected in reason
    assert 's3cr3t' not in reason and 'cdn.example' not in reason
    assert reason.isascii()


def test_incomplete_download_counts_segments_and_keeps_the_http_code():
    reason = download_reason(DownloadIncompleteError(12, detail='HTTP 403 ×12 (e.g. segment 4); access denied'))
    assert reason.startswith('12 video segments could not be downloaded (HTTP 403)')
    assert download_reason(DownloadIncompleteError(1)).startswith('1 video segment could not')


def test_adapter_error_survives_resolution(tmp_path, monkeypatch):
    """The real adapter: 123av answers 404, and the queue used to see only ValueError."""
    scraper = SimpleNamespace(get=lambda *a, **k: SimpleNamespace(status_code=404, text=''))
    monkeypatch.setattr(av123.Site123AV, '_get_scraper', classmethod(lambda cls: scraper))
    with pytest.raises(Exception, match='HTTP 404'):
        run_download(validate_job({'url': URL}), tmp_path, threading.Event(), lambda *a: None)


def test_unresolved_site_without_a_cause_still_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(sites, 'CreateSite', lambda *a, **k: SimpleNamespace(is_url_vaildate=lambda: False))
    with pytest.raises(ValueError, match='Video resolution failed'):
        run_download(validate_job({'url': URL}), tmp_path, threading.Event(), lambda *a: None)


def wait_for(check):
    deadline = time.time() + 10
    while time.time() < deadline:
        if check():
            return
        time.sleep(.02)
    raise AssertionError('timed out')


def blocked(*_a):
    raise MirrorsBlockedError('HTTP 403')


@pytest.mark.parametrize('delays', [(.01, .01), ()])
def test_gives_up_once_with_the_reason(tmp_path, delays):
    calls, rows = [], []
    q = QueueManager(tmp_path / 'out', tmp_path / 'state', runner=blocked, retry_delays=delays,
                     autostart=False, disk_floor_bytes=0, on_give_up=lambda job, why: calls.append((job, why)))
    q._history = SimpleNamespace(record=lambda *a, **k: rows.append((a, k)))
    q.add([{'url': URL}])
    q.start()
    try:
        wait_for(lambda: calls)
        time.sleep(.1)
    finally:
        q.close()
    assert len(calls) == 1 and len(rows) == len(delays) + 1
    job, why = calls[0]
    assert job['url'] == URL and 'blocked this server (HTTP 403)' in why and '(ref ' in why
    assert rows[-1][1]['detail'] == why


def test_cancelled_download_is_not_reported_as_given_up(tmp_path):
    calls, started = [], threading.Event()

    def runner(_job, _root, cancel, _progress):
        started.set()
        cancel.wait(5)
        raise MirrorsBlockedError('HTTP 403')

    q = QueueManager(tmp_path / 'out', tmp_path / 'state', runner=runner, retry_delays=(),
                     autostart=False, disk_floor_bytes=0, on_give_up=lambda *a: calls.append(a))
    q.add([{'url': URL}])
    q.start()
    try:
        assert started.wait(5)
        q.cancel(q.snapshot()['jobs'][0]['id'])
        wait_for(lambda: q.snapshot()['jobs'][0]['status'] == 'cancelled')
    finally:
        q.close()
    assert calls == []


def test_server_sends_one_alert(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(notify.WebhookNotifier, 'notify', lambda self, *a: sent.append(a))
    q = QueueManager(tmp_path / 'out', tmp_path / 'state', runner=blocked, retry_delays=(.01,),
                     autostart=False, disk_floor_bytes=0)
    server = make_server('127.0.0.1', 0, 'test-only-Z9k2W5m8P3r6D1v4J7x0N2c5', q)
    try:
        q.add([{'url': URL}])
        q.start()
        wait_for(lambda: any(e[0] == 'failed' for e in sent))
    finally:
        q.close()
        server.server_close()
    mine = [e for e in sent if e[1].startswith('Download failed')]
    assert len(mine) == 1
    assert mine[0][1] == 'Download failed after 1 auto-retry' and URL in mine[0][2]
