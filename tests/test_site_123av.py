import json
import pytest

from uav_downloader import sites
from uav_downloader.sites import av123
from uav_downloader.web.queue import validate_job


SAMPLE_HTML = """
<!doctype html>
<html>
<head><title>IDPC-007-Uncensored-Leaked — Sample Title — 123AV</title></head>
<body>
  <div class="sidebar">
    <a href="/en/actresses/yua-mikami">Yua Mikami</a>
  </div>
  <div class="watch-main">
    <h1>IDPC-007-Uncensored-Leaked — Sample Title - Nene Misumi</h1>
    <div class="watch__main" x-data="player(JSON.parse('[{\\u0022number\\u0022:1,\\u0022name\\u0022:\\u00221\\u0022,\\u0022url\\u0022:\\u0022https:\\\\/\\\\/sadie-shop.site\\\\/e\\\\/NL6W3N?poster=https%3A%2F%2Ficdn.123av.me%2Fcover.jpg\\u0022}]'), 1171731)">
      <div class="player" style="background-image:url('https://icdn.123av.me/cover.jpg')"></div>
    </div>
    <dl class="watch__info">
      <a class="chip" href="/en/actresses/misumi-nene">Misumi Nene</a>
    </dl>
  </div>
</body>
</html>
"""


@pytest.mark.parametrize("url,expected_slug", [
    ("https://123av.com/en/v/idpc-007-uncensored-leaked", "idpc-007-uncensored-leaked"),
    ("https://123av.com/en/v/fc2-ppv-5018087", "fc2-ppv-5018087"),
    ("https://www.123av.com/ja/v/ssis-001/", "ssis-001"),
    ("https://123av.com/v/abc-123", "abc-123"),
    ("https://123av.com/zh-tw/dm1/v/mida-837", "mida-837"),
])
def test_123av_url_validation_and_web_queue(url, expected_slug):
    assert av123.Site123AV.validate_url(url) == expected_slug
    assert sites.validate_url(url) is av123.Site123AV
    job = validate_job({"url": url})
    assert job["url"] == url


@pytest.mark.parametrize("bad_url", [
    "http://123av.com/en/v/idpc-007",
    "https://123av.com/en/actresses/misumi-nene",
    "https://123av.com/en/v/",
    "https://evil123av.com/en/v/idpc-007",
])
def test_123av_rejects_invalid_urls(bad_url):
    with pytest.raises(ValueError):
        validate_job({"url": bad_url})


def test_123av_parsers_and_get_url_infos(monkeypatch):
    episodes = av123.parse_123av_episodes(SAMPLE_HTML)
    assert len(episodes) == 1
    assert episodes[0]["url"] == "https://sadie-shop.site/e/NL6W3N?poster=https%3A%2F%2Ficdn.123av.me%2Fcover.jpg"

    stream_api, hdrs, poster = av123.build_123av_stream_request(episodes[0]["url"])
    assert stream_api.startswith("https://sadie-shop.site/stream?")
    assert "id=NL6W3N" in stream_api
    assert hdrs == {"Referer": "https://sadie-shop.site/", "Origin": "https://sadie-shop.site"}
    assert poster == "https://icdn.123av.me/cover.jpg"

    title, actresses, cover = av123.parse_123av_metadata(SAMPLE_HTML)
    assert title.startswith("IDPC-007-Uncensored-Leaked")
    assert actresses == ["Misumi Nene"]  # Sidebar Yua Mikami must NOT leak in
    assert cover == "https://icdn.123av.me/cover.jpg"

    class FakeResp:
        def __init__(self, status_code, text="", payload=None):
            self.status_code = status_code
            self.text = text
            self._payload = payload

        def json(self):
            return self._payload

    class FakeScraper:
        def get(self, url, **_kw):
            if "123av.com" in url:
                return FakeResp(200, text=SAMPLE_HTML)
            if "/stream?" in url:
                return FakeResp(200, payload={
                    "status": "ok",
                    "media": {"stream": "https://cdn.example.com/oo5/abc/video.m3u8"},
                })
            raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(av123.Site123AV, "_get_scraper", classmethod(lambda cls: FakeScraper()))
    site = sites.create_site("https://123av.com/en/v/idpc-007-uncensored-leaked", silence=True)
    site.get_url_infos()
    assert site._m3u8url == "https://cdn.example.com/oo5/abc/video.m3u8"
    assert site._actresses == ["Misumi Nene"]
    assert site._extra_headers["Referer"] == "https://sadie-shop.site/"


def test_123av_ssrf_guard_escaped_quotes_and_blocked_status(monkeypatch):
    from uav_downloader.sites.base import MirrorsBlockedError

    # Reject loopback/private embed URLs (SSRF guard)
    with pytest.raises(ValueError):
        av123.build_123av_stream_request("https://127.0.0.1/e/NL6W3N")
    with pytest.raises(ValueError):
        av123.build_123av_stream_request("https://localhost/e/NL6W3N")

    # Handle JS-escaped single quotes in episode names
    html_with_quote = (
        "x-data=\"player(JSON.parse('[{\\u0022name\\u0022:\\u0022Pt \\'1\\'\\u0022,"
        "\\u0022url\\u0022:\\u0022https:\\\\/\\\\/sadie-shop.site\\\\/e\\\\/ABC123\\u0022}]'))\""
    )
    eps = av123.parse_123av_episodes(html_with_quote)
    assert len(eps) == 1
    assert eps[0]["url"] == "https://sadie-shop.site/e/ABC123"

    # 403 raises MirrorsBlockedError so queue auto-retry kicks in
    class BlockedResp:
        status_code = 403
        text = "Just a moment..."

    class BlockedScraper:
        def get(self, *_a, **_kw):
            return BlockedResp()

    monkeypatch.setattr(av123.Site123AV, "_get_scraper", classmethod(lambda cls: BlockedScraper()))
    site = sites.create_site("https://123av.com/en/v/idpc-007-uncensored-leaked", silence=True)
    with pytest.raises(MirrorsBlockedError):
        site.get_url_infos()


def test_stream_api_redirect_to_private_host_is_refused(monkeypatch):
    from uav_downloader.sites import av123

    class R:
        def __init__(self, code, loc=''):
            self.status_code, self.headers = code, {'Location': loc}

    hops = []

    class S:
        def get(self, url, **kw):
            hops.append(url)
            assert kw.get('allow_redirects') is False
            return R(302, 'https://127.0.0.1/admin')

    monkeypatch.setattr(av123, '_is_safe_public_https_url', lambda u: '127.0.0.1' not in u)
    with pytest.raises(ValueError, match='non-public'):
        av123._get_checked_redirects(S(), 'https://cdn.example.com/stream', {})
    assert hops == ['https://cdn.example.com/stream']
