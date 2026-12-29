"""Adding a video again must not leave two jobs downloading it.

Seen in production: links pasted again while their job waited for an auto-retry got a second
retry chain (57 failed runs of one film) and 28 films were downloaded more than once.
"""
import time

import pytest

from uav_downloader.core.storage import StorageWriteError
from uav_downloader.web.queue import QueueManager, _norm_url

URL = 'https://missav.ws/dm79/en/iptd-258'


def _queue(tmp_path, runner=lambda *a: True, **kw):
    kw.setdefault('autostart', False)
    return QueueManager(tmp_path / 'dl', tmp_path / 'state', runner=runner, **kw)


def _set(q, identity, **fields):
    with q._condition:
        q._find(identity).update(fields)


def _wait(check, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if check():
            return True
        time.sleep(.02)
    return False


@pytest.mark.parametrize('a, b, same', [
    (URL, 'https://missav.ws/th/iptd-258', True),
    (URL, 'https://missav.ai/iptd-258/', True),
    (URL, 'https://www.missav.ws/dm13/IPTD-258', True),
    ('https://123av.com/en/v/ssk-111', 'https://www.123av.com/dm2/v/ssk-111', True),
    ('https://123av.com/zh-tw/v/ssk-111', 'https://123av.com/v/ssk-111', True),
    (URL, URL + '-uncensored-leak', False),
    ('https://missav.ws/th/hmdn-460', 'https://missav.ws/th/hmdn-460-2', False),
    (URL, 'https://123av.com/en/v/iptd-258', False),
    ('https://hanime1.me/watch?v=1', 'https://hanime1.me/watch?v=2', False),
    # Other sites keep their path as it is.
    ('https://jable.tv/videos/ab-123/', 'https://jable.tv/ab-123/', False),
])
def test_same_video_under_another_link(a, b, same):
    assert (_norm_url(a) == _norm_url(b)) is same


def test_a_job_waiting_for_auto_retry_is_not_added_again(tmp_path):
    q = _queue(tmp_path, runner=lambda *a: False, autostart=True, retry_delays=(60,))
    try:
        q.add_checked([{'url': URL}])
        assert _wait(lambda: q.snapshot()['jobs'][0]['next_retry_at'] > 0)
        for link in (URL, 'https://missav.ws/th/iptd-258'):
            added, dups = q.add_checked([{'url': link}])
            assert added == []
            assert 'waiting to retry; press Retry' in dups[0]['reason']
        assert len(q.snapshot()['jobs']) == 1
    finally:
        q.close()


@pytest.mark.parametrize('status', ['failed', 'cancelled', 'interrupted'])
def test_an_ended_job_is_replaced_by_the_new_one(tmp_path, status):
    q = _queue(tmp_path)
    other = {'url': 'https://missav.ws/en/abc-123'}
    try:
        old, kept = q.add([{'url': URL}, other])
        _set(q, old['id'], status=status, next_retry_at=0)
        _set(q, kept['id'], status=status, next_retry_at=0)
        added, dups = q.add_checked([{'url': URL, 'resolution': '720'}])
        assert dups == []
        rows = q.snapshot()['jobs']
        assert [r['id'] for r in rows] == [kept['id'], added[0]['id']]
        assert rows[1]['resolution'] == '720'
    finally:
        q.close()
    again = _queue(tmp_path)  # and it is saved that way
    try:
        assert [r['id'] for r in again.snapshot()['jobs']] == [kept['id'], added[0]['id']]
    finally:
        again.close()


@pytest.mark.parametrize('status', ['pending', 'running', 'cancelling', 'completed'])
def test_a_live_or_completed_job_still_blocks(tmp_path, status):
    q = _queue(tmp_path)
    try:
        old = q.add([{'url': URL}])[0]
        _set(q, old['id'], status=status)
        added, dups = q.add_checked([{'url': URL}])
        assert added == [] and f'({status})' in dups[0]['reason']
    finally:
        q.close()


def test_the_old_job_comes_back_when_saving_fails(tmp_path, monkeypatch):
    q = _queue(tmp_path)
    try:
        old = q.add([{'url': URL}])[0]
        _set(q, old['id'], status='failed')

        def broken():
            raise StorageWriteError(q.path, OSError('disk full'))
        with monkeypatch.context() as m:
            m.setattr(q, '_save', broken)
            with pytest.raises(StorageWriteError):
                q.add_checked([{'url': URL}])
        assert [r['id'] for r in q.snapshot()['jobs']] == [old['id']]
    finally:
        q.close()


def test_replacing_makes_room_in_a_full_queue(tmp_path, monkeypatch):
    monkeypatch.setattr('uav_downloader.web.queue.MAX_JOBS', 1)
    q = _queue(tmp_path)
    try:
        old = q.add([{'url': URL}])[0]
        with pytest.raises(ValueError, match='full'):
            q.add_checked([{'url': 'https://missav.ws/en/abc-123'}])
        _set(q, old['id'], status='failed')
        assert len(q.add_checked([{'url': URL}])[0]) == 1
    finally:
        q.close()


@pytest.mark.parametrize('on_disk, link, blocked', [
    ('KBI-018 Title.mp4', 'https://missav.ws/th/kbi-018-uncensored-leak', False),
    ('KBI-018-Uncensored-Leaked — Title.mp4', 'https://missav.ws/th/kbi-018', False),
    ('KBI-018-UNCENSORED-LEAK Title.mp4', 'https://123av.com/en/v/kbi-018-uncensored-leaked', True),
    ('KBI-018 Title.mp4', 'https://123av.com/en/v/kbi-018', True),
    ('KBI-018 Title.demosaic-hq.mp4', 'https://missav.ws/th/kbi-018', True),
    ('KBI-018 Title.demosaic.preview10s.mp4', 'https://missav.ws/th/kbi-018', False),
    ('KBI-018 Title.trim.mp4', 'https://missav.ws/th/kbi-018', False),
])
def test_files_on_disk_follow_the_same_rule_as_google_drive(tmp_path, on_disk, link, blocked):
    folder = tmp_path / 'dl' / 'Star'
    folder.mkdir(parents=True)
    (folder / on_disk).write_bytes(b'v')
    q = _queue(tmp_path)
    try:
        added, dups = q.add_checked([{'url': link}])
        assert (len(added), len(dups)) == ((0, 1) if blocked else (1, 0))
    finally:
        q.close()


def test_the_info_file_matches_another_language_link(tmp_path):
    folder = tmp_path / 'dl'
    folder.mkdir()
    (folder / 'film.mp4').write_bytes(b'v')
    (folder / 'film.info.json').write_text('{"url": "https://missav.ws/dm13/en/ssk-111"}')
    q = _queue(tmp_path)
    try:
        assert q.add_checked([{'url': 'https://missav.ws/th/ssk-111'}])[0] == []
    finally:
        q.close()


JABLE = 'https://jable.tv/videos/iptd-258/'


def test_the_same_film_from_another_site_is_one_job(tmp_path):
    q = _queue(tmp_path)
    try:
        added, dups = q.add_checked([{'url': URL}, {'url': JABLE}, {'url': URL + '-uncensored-leak'}])
        assert [j['url'] for j in added] == [URL, URL + '-uncensored-leak']  # the uncensored release is another video
        assert dups[0]['reason'] == f'Same video as missav.ws in this list: {JABLE}'
        for status in ('pending', 'running'):
            _set(q, added[0]['id'], status=status)
            again, dups = q.add_checked([{'url': JABLE}], allow_cloud=True)
            assert again == [] and dups[0]['reason'] == f'Already in queue ({status}) from missav.ws: {JABLE}'
    finally:
        q.close()


@pytest.mark.parametrize('fields', [
    {'status': 'failed', 'next_retry_at': 9e9}, {'status': 'failed'}, {'status': 'cancelled'},
    {'status': 'cancelling'}, {'status': 'interrupted'}, {'status': 'completed'},  # completed, then deleted from disk
])
def test_another_site_is_allowed_when_the_first_did_not_deliver(tmp_path, fields):
    q = _queue(tmp_path)
    try:
        first = q.add_checked([{'url': URL}])[0][0]
        _set(q, first['id'], **fields)
        added, dups = q.add_checked([{'url': JABLE}])
        assert len(added) == 1 and dups == []
        assert len(q.snapshot()['jobs']) == 2
    finally:
        q.close()
