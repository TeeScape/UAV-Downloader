import time

import pytest

from uav_downloader.web.queue import QueueManager
from uav_downloader.web.watch import WatchManager, validate_listing_url

LIST = 'https://jable.tv/models/someone/'


def _v(n):
    return {'url': f'https://jable.tv/videos/abc-{n:03d}/'}


@pytest.fixture
def env(tmp_path):
    q = QueueManager(tmp_path / 'dl', tmp_path / 'st', runner=lambda *a: True, autostart=False, retry_delays=())
    pages = {'items': [_v(1), _v(2)]}
    w = WatchManager(tmp_path / 'st', q, fetcher=lambda site, url: list(pages['items']), autostart=False)
    yield q, w, pages, tmp_path
    w.close(); q.close()


def test_listing_url_validation():
    assert validate_listing_url(LIST) == (LIST, 'jable')
    for bad in ('http://jable.tv/models/x/', 'https://evil.com/x', 'https://user@jable.tv/', 5):
        with pytest.raises(ValueError):
            validate_listing_url(bad)


def test_baseline_then_new_only(env):
    q, w, pages, _ = env
    wid = w.add({'url': LIST, 'interval_h': 6})['watches'][0]['id']
    assert w.check(wid) == 0                    # baseline, nothing queued
    assert q.snapshot()['jobs'] == []
    pages['items'] = [_v(3), _v(1), _v(2)]
    assert w.check(wid) == 1
    jobs = q.snapshot()['jobs']
    assert [j['url'] for j in jobs] == [_v(3)['url']]
    assert jobs[0]['organize_by_actress'] is True
    assert w.check(wid) == 0                    # already seen
    row = w.list()['watches'][0]
    assert row['total_queued'] == 1 and row['last_status'] == 'No new videos'


def test_fetch_error_and_persistence(env):
    q, w, pages, tmp = env
    wid = w.add({'url': LIST, 'subtitle_mode': 'th'})['watches'][0]['id']
    w.check(wid)
    w._fetch = lambda s, u: (_ for _ in ()).throw(RuntimeError('blocked'))
    assert w.check(wid) == 0
    assert w.list()['watches'][0]['last_status'].startswith('Check failed')
    w2 = WatchManager(tmp / 'st', q, fetcher=lambda s, u: [_v(9)], autostart=False)
    row = w2.list()['watches'][0]
    assert row['seen_count'] == 2 and row['subtitle_mode'] == 'th'
    assert w2.check(wid) == 1
    assert q.snapshot()['jobs'][0]['subtitle_mode'] == 'th'


def test_add_rejects_bad_input(env):
    _, w, _, _ = env
    with pytest.raises(ValueError):
        w.add({'url': LIST, 'interval_h': 5})
    with pytest.raises(ValueError):
        w.add({'url': LIST, 'extra': 1})
    w.add({'url': LIST})
    with pytest.raises(ValueError):
        w.add({'url': LIST})
