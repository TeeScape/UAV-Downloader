"""Links are pasted as the browser or a share button gives them: ?utm_…, #t=…, th.xhamster.com."""
import pytest

from uav_downloader.web.cloud_index import CloudIndex
from uav_downloader.web.queue import QueueManager, clean_video_url, owned_keys, validate_job

XH = 'https://xhamster.com/videos/a-sample-title-xhAb0Cd'


@pytest.mark.parametrize('pasted, saved', [
    ('https://jable.tv/videos/abc-123/?utm_source=x&fbclid=1', 'https://jable.tv/videos/abc-123/'),
    ('https://missav.ws/dm12/en/abc-123#t=30', 'https://missav.ws/dm12/en/abc-123'),
    ('https://123av.com/en/v/abc-123?ref=home#top', 'https://123av.com/en/v/abc-123'),
    ('https://supjav.com/123456.html?', 'https://supjav.com/123456.html'),
    ('https://hanime1.me/watch?utm_source=x&v=12345&t=9#c', 'https://hanime1.me/watch?v=12345'),
    # What was in the extra part, a private token included, is never stored.
    ('https://jable.tv/videos/test-123/?token=private#secret', 'https://jable.tv/videos/test-123/'),
    ('https://hanime1.me/watch?v=12345&token=private', 'https://hanime1.me/watch?v=12345'),
    (XH + '?from=search#comments', XH),
    ('https://th.xhamster.com/videos/a-sample-title-xhAb0Cd', XH),
    ('https://www.xhamster.com/videos/a-sample-title-xhAb0Cd', XH),
    ('https://xhamster3.com/videos/a-sample-title-xhAb0Cd', XH),
    ('https://xhamster.desi/videos/a-sample-title-xhAb0Cd?x=1', XH),
])
def test_a_pasted_link_is_saved_clean(pasted, saved):
    assert validate_job({'url': pasted})['url'] == saved
    assert validate_job({'url': saved})['url'] == saved


@pytest.mark.parametrize('url', [
    'https://hanime1.me/watch?v=1&v=2',
    'https://hanime1.me/watch?v=abc',
    'https://hanime1.me/watch?list=5',
    'https://user@th.xhamster.com/videos/a-xhAb0Cd',
    'https://xhamster.com:8443/videos/a-xhAb0Cd',
    'https://xhamster.com.evil.test/videos/a-xhAb0Cd',
    'https://evilxhamster.com/videos/a-xhAb0Cd',
    'https://evil.test/?u=https://xhamster.com/videos/a-xhAb0Cd',
    'http://th.xhamster.com/videos/a-xhAb0Cd',
    'https://jable.tv/videos/../x/?a=1',
    'https://jable.tv/?q=abc-123',
    'https://huangguoai.com/video/123/?ep=2',  # another episode, not an extra
    'https://huangguoai.com/video/123/#ep-2',
    'https://rapidgator.net/file/0123456789abcdef0123456789abcdef?x=1',
    'https://[bad/videos/x',
])
def test_cleaning_does_not_let_other_addresses_in(url):
    clean_video_url(url)
    with pytest.raises(ValueError):
        validate_job({'url': url})


def test_the_same_video_pasted_two_ways_is_one_job(tmp_path):
    q = QueueManager(tmp_path / 'dl', tmp_path / 'state', runner=lambda *a: True, autostart=False)
    added, dups = q.add_checked([{'url': XH + '?a=1'}, {'url': 'https://de.xhamster.com/videos/titel-xhAb0Cd'}])
    assert [job['url'] for job in added] == [XH]
    assert len(dups) == 1
    q.close()


def test_a_bad_link_does_not_stop_the_others(tmp_path):
    q = QueueManager(tmp_path / 'dl', tmp_path / 'state', runner=lambda *a: True, autostart=False)
    bad = 'https://example.com/a?b=1'
    added, left = q.add_checked([{'url': bad}, {'url': XH}, {'url': 'not a link'}])
    assert [job['url'] for job in added] == [XH]
    # As pasted, so the page can put them back in the box.
    assert [row['url'] for row in left] == [bad, 'not a link']
    assert left[0]['reason'] == f'Only supported HTTPS video URLs are accepted: {bad}'
    assert not any(row['cloud'] for row in left)
    with pytest.raises(ValueError, match='accepted$'):
        q.add_checked([{'url': 'https://example.com/a'}])
    q.close()


@pytest.mark.parametrize('batch', [
    [{'url': XH}, {'url': XH + '1', 'resolution': '9000p'}],  # wrong settings are not one bad link
    [{'url': XH}, {'url': 5}],
    [{'url': XH}, 'text'],
])
def test_a_malformed_request_adds_nothing(tmp_path, batch):
    q = QueueManager(tmp_path / 'dl', tmp_path / 'state', runner=lambda *a: True, autostart=False)
    with pytest.raises(ValueError):
        q.add_checked(batch)
    assert q.snapshot()['jobs'] == []
    q.close()


@pytest.mark.parametrize('name, link, owned', [
    ('A sample title. xhAb0Cd.mp4', XH, True),
    ('My top-10 clips_xhAb0Cd.converted.mp4', XH, True),  # a long title, cut
    ('A sample title xhAb0Ce.mp4', XH, False),
    ('A sample title xhAb0Cd.trim.mp4', XH, False),
    ('Older video 11652921.mp4', 'https://xhamster.com/videos/older-video-11652921', True),
])
def test_an_xhamster_file_is_known_by_its_id(tmp_path, name, link, owned):
    index = CloudIndex(tmp_path, autostart=False)
    index.add('converted/' + name)
    assert bool(index.find(link)) is owned
    (tmp_path / 'dl').mkdir()
    (tmp_path / 'dl' / name).write_bytes(b'x')
    q = QueueManager(tmp_path / 'dl', tmp_path / 'state', runner=lambda *a: True, autostart=False)
    added, dups = q.add_checked([{'url': link}])
    assert bool(dups) is owned and bool(added) is not owned
    q.close()


@pytest.mark.parametrize('name, key', [
    ('Top-10 best moments 1234567.mp4', ['top-10', '1234567']),  # an old xHamster video or a film: both
    ('SSIS-001 found on xhamster.mp4', ['ssis-001']),
    ('My top-10 clips xhAb0Cd.mp4', ['xhAb0Cd']),
    ('no code here.mp4', []),
])
def test_film_codes_still_count_in_other_files(name, key):
    assert owned_keys(name) == [(k, False) for k in key]


def test_only_another_site_makes_the_same_film(tmp_path):
    q = QueueManager(tmp_path / 'dl', tmp_path / 'state', autostart=False)
    part = 'https://rapidgator.net/file/' + 31 * 'a' + '%d/ABC-123.part%d.rar.html'
    added, dups = q.add_checked([{'url': part % (i, i)} for i in (1, 2, 3)])
    assert len(added) == 3 and dups == []
    jable = 'https://jable.tv/videos/xyz-123'
    added, dups = q.add_checked([{'url': u} for u in (jable + '/', jable + '-c/', 'https://missav.ws/en/xyz-123')])
    assert len(added) == 2 and [d['url'] for d in dups] == ['https://missav.ws/en/xyz-123']
    q.close()
