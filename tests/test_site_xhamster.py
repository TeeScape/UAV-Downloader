import json

import m3u8
import pytest

from uav_downloader import sites
from uav_downloader.sites import xhamster
from uav_downloader.sites.base import M3U8Crawler
from uav_downloader.web.download_errors import download_reason
from uav_downloader.web.queue import _norm_url, validate_job, video_key

URL = 'https://xhamster.com/videos/a-sample-title-xhAb0Cd'
STREAM = 'https://cdn.example.com/sig-1==,1798466400/media=hls4/multi=1280x720:720p/1/_TPL_.h264.mp4.m3u8'


def page(stream=STREAM, initials=None):
    initials = initials if initials is not None else json.dumps({
        'videoModel': {'title': 'A Sample; Title'},
        'videoTagsComponent': {'tags': [{'name': 'Some Channel', 'isChannel': True},
                                        {'name': 'Jane Doe', 'isPornstar': True},
                                        {'name': 'Jane Doe', 'isPornstar': True}]}})
    link = f'<link rel="preload" href="{stream}" as="fetch" crossorigin="true"/>' if stream else ''
    return (f'<html><head><meta property="og:title" content="Page title"/>'
            f'<meta property="og:image" content="https://cdn.example.com/cover.webp"/>{link}'
            f'<link rel="preload" href="https://cdn.example.com/a.webp" as="image"/></head>'
            f'<body><script>window.initials={initials};</script></body></html>')


class Resp:
    def __init__(self, text='', status=200):
        self.text, self.status_code = text, status


@pytest.fixture
def site(monkeypatch, tmp_path):
    monkeypatch.setattr(xhamster, '_is_safe_public_https_url', lambda url: str(url).startswith('https://'))

    def make(resp):
        monkeypatch.setattr(xhamster.SiteXHamster, '_get_page', staticmethod(lambda url: resp))
        return sites.create_site(URL, str(tmp_path), True)
    return make


@pytest.mark.parametrize('url,identity', [
    (URL, 'xhAb0Cd'),
    ('https://www.xhamster.com/videos/older-video-11652921/', '11652921'),
    ('https://xhamster.com/videos/xhAb0Cd', 'xhAb0Cd'),
])
def test_video_addresses_are_accepted(url, identity):
    assert sites.validate_url(url) is xhamster.SiteXHamster
    assert xhamster.SiteXHamster.validate_url(url) == identity
    assert validate_job({'url': url})['url'] == url.replace('www.', '')


@pytest.mark.parametrize('url', [
    'http://xhamster.com/videos/a-xhAb0Cd', 'https://xhamster.com/channels/av-jiali',
    'https://xhamster.com/videos/', 'https://evilxhamster.com/videos/a-xhAb0Cd',
    'https://xhamster.com.evil.test/videos/a-xhAb0Cd', URL + '/../x',
])
def test_other_addresses_are_refused(url):
    with pytest.raises(ValueError):
        validate_job({'url': url})


def test_the_page_gives_title_performers_cover_and_stream(site):
    job = site(Resp(page()))
    assert job.is_url_vaildate() and job._m3u8url == STREAM
    assert job.target_name().endswith(' xhAb0Cd') and 'Sample' in job.target_name()
    assert job.actresses() == ('Jane Doe',)
    assert job._imageUrl == 'https://cdn.example.com/cover.webp'


@pytest.mark.parametrize('initials', ['{broken', '[]', '{"videoModel": null, "videoTagsComponent": []}'])
def test_changed_page_data_still_downloads(site, initials):
    job = site(Resp(page(initials=initials)))
    assert job.is_url_vaildate() and job.target_name() == 'Page title xhAb0Cd'


@pytest.mark.parametrize('resp,reason', [
    (Resp(status=404), 'no such video'),
    (Resp(status=403), 'blocked this server'),
    (Resp(page(stream='')), 'No playable video'),
    (Resp(page(stream='http://cdn.example.com/x.m3u8')), 'No playable video'),
])
def test_failures_say_why(site, resp, reason):
    job = site(resp)
    assert not job.is_url_vaildate()
    assert reason in download_reason(job._last_error)


def playlist(signature, name='720p.h264'):
    uri = f'https://cdn.example.com/{signature}/media=hls4/1/{name}.mp4.m3u8'
    out = m3u8.loads(f'#EXTM3U\n#EXTINF:4,\n{name}/seg-1.ts\n#EXTINF:4,\n{name}/seg-2.ts\n#EXT-X-ENDLIST\n', uri=uri)
    out._uav_response_url = uri
    return out


def test_a_new_signature_keeps_the_saved_segments(site, monkeypatch):
    def fingerprint(*args):
        monkeypatch.setattr(M3U8Crawler, '_load_m3u8', lambda self, url: playlist(*args))
        job = site(Resp(page()))
        job._create_m3u8()
        assert len(job._tsList) == 2
        return job._playlist_fingerprint
    first = fingerprint('sig-1==,1798466400')
    assert first == fingerprint('sig-2==,1798480800')
    assert first != fingerprint('sig-1==,1798466400', '480p.h264')


def test_a_codec_that_cannot_be_joined_is_refused(site, monkeypatch):
    fmp4 = m3u8.loads('#EXTM3U\n#EXT-X-MAP:URI="init.mp4"\n#EXTINF:4,\nseg-1.m4s\n', uri=STREAM)
    monkeypatch.setattr(M3U8Crawler, '_load_m3u8', lambda self, url: fmp4)
    with pytest.raises(Exception) as err:
        site(Resp(page()))._create_m3u8()
    assert 'No playable video' in download_reason(err.value)


def test_duplicates_go_by_the_id_not_by_words_in_the_title():
    assert _norm_url(URL) == _norm_url('https://www.xhamster.com/videos/new-title-xhAb0Cd/')
    assert _norm_url(URL) != _norm_url('https://xhamster.com/videos/a-sample-title-xhAb0Ce')
    assert video_key('https://xhamster.com/videos/my-top-10-clips-xhAb0Cd') == ('xhAb0Cd', False)
    assert video_key('https://123av.com/en/v/ssis-001') == ('ssis-001', False)
