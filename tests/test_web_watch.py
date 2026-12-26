import json
import re
import time

import pytest

from uav_downloader.web import ui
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


# ---- filters (keyword / length) ----
from uav_downloader.web.watch import filter_reason, parse_minutes, validate_filters  # noqa: E402


def test_parse_minutes():
    assert parse_minutes('1:58:32') == pytest.approx(118 + 32 / 60)
    assert parse_minutes('58:30') == pytest.approx(58.5)
    assert parse_minutes('120 min') == 120 and parse_minutes('95分') == 95
    assert parse_minutes('') is None and parse_minutes('HD') is None and parse_minutes(None) is None


def test_validate_filters():
    f = validate_filters({'include': 'ssis, , SSIS ,ipx', 'exclude': ['VR'], 'min_minutes': 60})
    assert f == {'include': ['ssis', 'ipx'], 'exclude': ['VR'], 'min_minutes': 60, 'max_minutes': 0}
    assert validate_filters(None)['include'] == []
    for bad in ({'min_minutes': -1}, {'min_minutes': 601}, {'min_minutes': True}, {'max_minutes': 1.5},
                {'min_minutes': 90, 'max_minutes': 60}, {'include': [1]}, {'include': ['x' * 41]},
                {'include': [str(i) for i in range(11)]}, {'other': 1}, 'x'):
        with pytest.raises(ValueError):
            validate_filters(bad)


def test_filter_reason():
    f = validate_filters({'include': ['Saryu'], 'exclude': ['VR'], 'min_minutes': 60, 'max_minutes': 180})
    ok = {'url': 'https://jable.tv/videos/ipz-209/', 'title': 'IPZ-209 Usui Saryu', 'duration': '2:00:00'}
    assert filter_reason(ok, f) == ''
    assert filter_reason({**ok, 'title': 'Other'}, f) == 'keyword'
    assert filter_reason({**ok, 'title': 'Saryu VR special'}, f) == 'excluded'
    assert filter_reason({**ok, 'duration': '45:00'}, f) == 'too short'
    assert filter_reason({**ok, 'duration': '4:00:00'}, f) == 'too long'
    assert filter_reason({**ok, 'duration': ''}, f) == ''                  # unknown length passes
    assert filter_reason({'url': 'https://x/saryu-1/'}, f) == ''          # keyword may match the URL


def test_filters_applied_on_check_and_seen(env):
    q, w, pages, _ = env
    wid = w.add({'url': LIST, 'filters': {'exclude': ['vr'], 'min_minutes': 60}})['watches'][0]['id']
    w.check(wid)                                                          # baseline
    pages['items'] = [
        {'url': 'https://jable.tv/videos/abc-010/', 'title': 'Long one', 'duration': '2:01:00'},
        {'url': 'https://jable.tv/videos/abc-011/', 'title': 'VR thing', 'duration': '2:01:00'},
        {'url': 'https://jable.tv/videos/abc-012/', 'title': 'Short', 'duration': '20:00'},
        {'url': 'https://jable.tv/videos/abc-013/', 'title': 'No length'},
    ] + pages['items']
    assert w.check(wid) == 2
    urls = [j['url'] for j in q.snapshot()['jobs']]
    assert urls == ['https://jable.tv/videos/abc-010/', 'https://jable.tv/videos/abc-013/']
    row = w.list()['watches'][0]
    assert row['total_filtered'] == 2 and '2 filtered out' in row['last_status']
    assert w.check(wid) == 0                                              # filtered ones are not retried
    assert w.list()['watches'][0]['last_status'] == 'No new videos'


def test_update_settings_and_persist(env):
    q, w, pages, tmp = env
    wid = w.add({'url': LIST})['watches'][0]['id']
    out = w.update(wid, {'label': ' Saryu ', 'interval_h': 6, 'subtitle_mode': 'th',
                         'filters': {'include': ['saryu']}})
    row = out['watches'][0]
    assert row['label'] == 'Saryu' and row['interval_h'] == 6 and row['filters']['include'] == ['saryu']
    for bad in ({}, {'url': LIST}, {'label': ''}, {'interval_h': 5}, {'interval_h': True},
                {'filters': {'min_minutes': -1}}):
        with pytest.raises(ValueError):
            w.update(wid, bad)
    with pytest.raises(ValueError):
        w.update('nope', {'label': 'x'})
    w2 = WatchManager(tmp / 'st', q, fetcher=lambda s, u: [], autostart=False)
    assert w2.list()['watches'][0]['filters']['include'] == ['saryu']


# ---- cloud export ----
def test_export_settings_reach_the_queued_job_and_survive_a_restart(env):
    q, w, pages, tmp = env
    row = w.add({'url': LIST, 'auto_export': 'gdrive', 'delete_after_export': True})['watches'][0]
    assert row['auto_export'] == 'gdrive' and row['delete_after_export'] is True
    w.check(row['id'])
    w2 = WatchManager(tmp / 'st', q, fetcher=lambda s, u: [_v(9)], autostart=False)
    assert w2.check(row['id']) == 1
    job = q._jobs[0]
    assert job['auto_export'] == 'gdrive' and job['delete_after_export'] is True


def test_a_watch_saved_before_the_export_option_does_not_export(env):
    q, w, _, tmp = env
    w.add({'url': LIST})
    for bad in ({}, {'auto_export': 'dropbox', 'delete_after_export': True}, {'auto_export': [], 'delete_after_export': 'yes'}):
        data = json.loads(w.path.read_text())
        for key in ('auto_export', 'delete_after_export'):
            data['watches'][0].pop(key, None)
        data['watches'][0].update(bad)
        w.path.write_text(json.dumps(data))
        row = WatchManager(tmp / 'st', q, autostart=False).list()['watches'][0]
        assert row['auto_export'] == 'none' and row['delete_after_export'] is False


def test_export_can_be_edited_and_delete_needs_an_export(env):
    _, w, _, _ = env
    wid = w.add({'url': LIST, 'delete_after_export': True})['watches'][0]['id']
    assert w.list()['watches'][0]['delete_after_export'] is False
    row = w.update(wid, {'auto_export': 'both', 'delete_after_export': True})['watches'][0]
    assert row['auto_export'] == 'both' and row['delete_after_export'] is True
    row = w.update(wid, {'auto_export': 'none'})['watches'][0]
    assert row['auto_export'] == 'none' and row['delete_after_export'] is False
    for bad in ({'auto_export': 'dropbox'}, {'auto_export': []}, {'delete_after_export': 1}):
        with pytest.raises(ValueError):
            w.update(wid, bad)


# ---- new videos are never lost ----
@pytest.mark.parametrize('error', [ValueError('Queue is closed or full'), OSError('disk')])
def test_videos_the_queue_refused_are_tried_again(env, monkeypatch, error):
    q, w, pages, _ = env
    wid = w.add({'url': LIST})['watches'][0]['id']
    w.check(wid)
    pages['items'] = [_v(3), _v(1), _v(2)]

    def refuse(jobs):
        raise error
    with monkeypatch.context() as m:
        m.setattr(q, 'add_checked', refuse)
        assert w.check(wid) == 0
    assert w.list()['watches'][0]['last_status'].startswith('Queue refused, will retry')
    assert w.check(wid) == 1
    assert [j['url'] for j in q.snapshot()['jobs']] == [_v(3)['url']]


def test_videos_over_the_limit_are_queued_by_the_next_check(env):
    q, w, pages, _ = env
    wid = w.add({'url': LIST})['watches'][0]['id']
    w.check(wid)
    pages['items'] = [_v(n) for n in range(10, 35)]
    assert w.check(wid) == 20
    assert w.check(wid) == 5
    assert w.check(wid) == 0
    assert len(q.snapshot()['jobs']) == 25


def test_the_add_form_and_the_editor_offer_the_same_exports():
    page = re.search(r'id="watch-export".*?</select>', ui.HTML, re.S).group(0)
    script = re.search(r'const WATCH_EXPORTS = (\[\[.*?\]\]);', ui.JS).group(1)
    assert re.findall(r'<option value="([^"]+)">([^<]+)<', page) == [tuple(p) for p in json.loads(script)]
