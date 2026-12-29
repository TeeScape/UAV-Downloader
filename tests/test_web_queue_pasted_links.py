"""Links are pasted as the browser or a share button gives them: ?utm_…, #t=…, th.xhamster.com."""
import pytest

from uav_downloader.web.queue import QueueManager, clean_video_url, validate_job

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


def test_a_bad_link_in_a_list_is_named_and_nothing_is_added(tmp_path):
    q = QueueManager(tmp_path / 'dl', tmp_path / 'state', runner=lambda *a: True, autostart=False)
    with pytest.raises(ValueError, match=r'Only supported HTTPS video URLs are accepted: https://example\.com/a$'):
        q.add_checked([{'url': XH}, {'url': 'https://example.com/a'}])
    assert q.snapshot()['jobs'] == []
    with pytest.raises(ValueError, match='accepted$'):
        q.add_checked([{'url': 'https://example.com/a'}])
    q.close()
