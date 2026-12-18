#!/usr/bin/env python
# coding: utf-8
"""Downloader adapter for 123av.com video pages."""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import threading
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import cloudscraper
from bs4 import BeautifulSoup

try:
    from curl_cffi import requests as cffi_requests
    _use_cffi = True
except ImportError:
    _use_cffi = False

from uav_downloader.sites.base import M3U8Crawler, MirrorsBlockedError, request_headers

AV123_VIDEO_HOSTS = frozenset({'123av.com', 'www.123av.com'})

_PLAYER_JSON_RE = re.compile(r"player\(\s*JSON\.parse\(\s*'((?:\\.|[^'\\])*)'\s*\)", re.DOTALL)
_EMBED_HASH_RE = re.compile(r'/e/([A-Za-z0-9_]+)')
_BG_IMAGE_RE = re.compile(r'background-image\s*:\s*url\(\s*[\'"]?(https?://[^\'"\)\s]+)', re.I)


def _is_safe_public_https_url(url: str) -> bool:
    sp = urlsplit(str(url or '').strip())
    if sp.scheme != 'https' or not sp.hostname or sp.username or sp.password:
        return False
    try:
        if sp.port not in (None, 443):
            return False
    except ValueError:  # malformed port
        return False
    host = sp.hostname.lower().rstrip('.')
    if host in {'localhost', '127.0.0.1', '::1'} or host.endswith(('.local', '.localhost')):
        return False
    # Resolve, so '127.1', '2130706433', '0x7f000001' and names pointing at
    # private ranges are caught too. Unresolvable names fail later anyway.
    try:
        addrs = [i[4][0] for i in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)]
    except (OSError, UnicodeError):
        addrs = [host]
    for addr in addrs:
        try:
            ip = ipaddress.ip_address(addr.split('%', 1)[0])
        except ValueError:
            continue
        if getattr(ip, 'ipv4_mapped', None):
            ip = ip.ipv4_mapped
        if not ip.is_global:
            return False
    return True


def parse_123av_episodes(html_text: str) -> list[dict]:
    """Extract episode list [{number, name, url}, ...] from 123av watch page HTML."""
    m = _PLAYER_JSON_RE.search(html_text or '')
    if not m:
        return []
    raw_js_str = m.group(1)
    # Convert JS single-quoted string escapes (\') before JSON decoding
    cleaned_js = raw_js_str.replace("\\'", "'")
    try:
        decoded = json.loads('"' + cleaned_js.replace('"', '\\"') + '"')
        data = json.loads(decoded)
    except Exception:
        try:
            decoded = cleaned_js.replace('\\/', '/').replace('\\u0022', '"')
            data = json.loads(decoded)
        except Exception:
            return []
    if not isinstance(data, list):
        return []
    episodes: list[dict] = []
    for item in data:
        if isinstance(item, dict) and isinstance(item.get('url'), str) and _is_safe_public_https_url(item['url']):
            episodes.append(item)
    return episodes


_MAX_STREAM_REDIRECTS = 5


def _get_checked_redirects(scraper, url, headers):
    """GET the embed stream API, following redirects by hand so every hop
    passes the same public-HTTPS check as the first URL (no SSRF via 30x)."""
    for _ in range(_MAX_STREAM_REDIRECTS + 1):
        if not _is_safe_public_https_url(url):
            raise ValueError('Embed stream API redirected to a non-public address')
        resp = scraper.get(url, headers=headers, timeout=20, allow_redirects=False)
        if resp.status_code not in (301, 302, 303, 307, 308):
            return resp
        url = urljoin(url, resp.headers.get('Location') or '')
    raise ValueError('Embed stream API redirected too many times')


def build_123av_stream_request(embed_url: str) -> tuple[str, dict[str, str], str]:
    """Build (stream_api_url, headers, poster_url) from a 123av embed player URL."""
    if not _is_safe_public_https_url(embed_url):
        raise ValueError('Invalid or unsafe 123av embed URL')
    sp = urlsplit(embed_url)
    hm = _EMBED_HASH_RE.search(sp.path or '')
    if not hm:
        raise ValueError('Could not locate embed video hash ID')
    hash_id = hm.group(1)
    params = dict(parse_qsl(sp.query, keep_blank_values=True))
    poster_url = params.get('poster', '')
    params['id'] = hash_id
    stream_api = urlunsplit((sp.scheme, sp.netloc, '/stream', urlencode(params), ''))
    origin = f'{sp.scheme}://{sp.netloc}'
    headers = {
        'Referer': f'{origin}/',
        'Origin': origin,
    }
    return stream_api, headers, poster_url


def parse_123av_metadata(html_text: str) -> tuple[str, list[str], str]:
    """Return (title, actresses, cover_url) from 123av watch page HTML."""
    soup = BeautifulSoup(html_text or '', 'html.parser')

    title = ''
    h1 = soup.find('h1')
    if h1:
        title = h1.get_text(' ', strip=True)
    if not title and soup.title:
        title = re.sub(r'\s*[—-]\s*123AV\s*$', '', soup.title.get_text(' ', strip=True), flags=re.I)

    # Extract actresses strictly from the video metadata block (never sidebar popular lists)
    scope = soup.select_one('.watch__info') or soup.select_one('.watch-main')
    actresses: list[str] = []
    if scope is not None:
        skip = {'actresses', 'actress', 'cast', '女優', '女优'}
        for link in scope.select('a[href*="/actresses/"]'):
            href = (link.get('href') or '').rstrip('/')
            if href.endswith('/actresses'):
                continue
            name = link.get_text(' ', strip=True)
            if name and name.lower() not in skip:
                actresses.append(name)
    actresses = list(dict.fromkeys(actresses))

    cover_url = ''
    player_el = soup.select_one('.player')
    if player_el is not None:
        bm = _BG_IMAGE_RE.search(str(player_el.get('style') or ''))
        if bm:
            cover_url = bm.group(1)
    if not cover_url:
        og = soup.find('meta', attrs={'property': 'og:image'})
        if og and og.get('content'):
            cover_url = str(og['content']).strip()

    return title, actresses, cover_url


class Site123AV(M3U8Crawler):
    """Downloader for 123av.com."""

    segment_worker_cap = 6
    respect_segment_denials = True
    segment_retry_rounds = 8
    segment_retry_base_delay = 1.0
    segment_retry_max_delay = 6.0

    website_pattern = (
        r'https://(?:www\.)?123av\.com/'
        r'(?:[a-z]{2}(?:-[a-z]{2})?/)?(?:dm\d+/)?v/'
        r'([a-zA-Z0-9][a-zA-Z0-9._-]*)/?$'
    )
    website_dirname_pattern = website_pattern

    _shared_scraper = None
    _scraper_lock = threading.Lock()

    @classmethod
    def validate_url(cls, url):
        if not isinstance(url, str) or len(url) > 2048:
            return None
        return super().validate_url(url)

    @classmethod
    def _get_scraper(cls):
        with cls._scraper_lock:
            if cls._shared_scraper is None:
                proxy_url = os.environ.get('UAV_123AV_PROXY', '').strip()
                proxies = {'http': proxy_url, 'https': proxy_url} if proxy_url else None
                if _use_cffi:
                    cls._shared_scraper = cffi_requests.Session(impersonate='chrome', proxies=proxies)
                else:
                    cls._shared_scraper = cloudscraper.create_scraper(
                        browser=request_headers, delay=10)
                    if proxies:
                        cls._shared_scraper.proxies.update(proxies)
            return cls._shared_scraper

    def _load_m3u8(self, url):
        playlist = super()._load_m3u8(url)
        if getattr(playlist, 'playlists', None):
            base = self._playlist_base(playlist, url)
            bases: list[tuple[int, str]] = []
            for pl in playlist.playlists:
                uri = getattr(pl, 'uri', '') or ''
                if not uri:
                    continue
                full = urljoin(base, uri)
                dir_base = full.rsplit('/', 1)[0] + '/'
                res = getattr(getattr(pl, 'stream_info', None), 'resolution', None)
                height = int(res[1]) if (isinstance(res, tuple) and len(res) == 2 and res[1]) else 0
                bases.append((height, dir_base))
            bases.sort(key=lambda item: item[0], reverse=True)
            seen: list[str] = []
            for _h, b in bases:
                if b not in seen:
                    seen.append(b)
            if len(seen) > 1:
                self._variant_bases = seen
        return playlist

    def _media_get(self, url, timeout=20, stream=False):
        response = super()._media_get(url, timeout=timeout, stream=stream)
        if response.status_code in (403, 404, 410) and getattr(self, '_variant_bases', None):
            matched_base = next((b for b in self._variant_bases if url.startswith(b)), None)
            if matched_base is not None:
                seg_tail = url[len(matched_base):]
                for alt_base in self._variant_bases:
                    if alt_base == matched_base:
                        continue
                    alt_resp = super()._media_get(alt_base + seg_tail, timeout=timeout, stream=stream)
                    if alt_resp.status_code == 200:
                        close = getattr(response, 'close', None)
                        if callable(close):
                            try:
                                close()
                            except Exception:
                                pass
                        return alt_resp
                    close_alt = getattr(alt_resp, 'close', None)
                    if callable(close_alt):
                        try:
                            close_alt()
                        except Exception:
                            pass
        return response

    def get_url_infos(self):
        scraper = self._get_scraper()
        page_headers = {
            'Referer': 'https://123av.com/',
            'Accept-Language': 'en-US,en;q=0.9',
        }
        resp = scraper.get(self._url, headers=page_headers, timeout=20)
        if resp.status_code in (403, 429, 503):
            raise MirrorsBlockedError(f'123AV blocked request (HTTP {resp.status_code}); retry later or check IP/VPN')
        if resp.status_code != 200:
            raise Exception(f'Failed to load 123AV page (HTTP {resp.status_code}): {self._url}')

        html_text = resp.text
        title, actresses, cover_url = parse_123av_metadata(html_text)
        episodes = parse_123av_episodes(html_text)
        if not episodes:
            raise Exception(f'No playable source found on 123AV page: {self._url}')

        self._targetName = title or self.validate_url(self._url) or '123av_video'
        self._actresses = actresses
        if cover_url:
            self._imageUrl = cover_url

        last_err = None
        for ep in episodes:
            try:
                stream_api, embed_headers, poster_url = build_123av_stream_request(ep['url'])
                if poster_url and (not self._imageUrl or 'logo-square' in self._imageUrl):
                    self._imageUrl = poster_url
                sresp = _get_checked_redirects(scraper, stream_api, embed_headers)
                if sresp.status_code != 200:
                    last_err = f'Embed stream API returned HTTP {sresp.status_code}'
                    continue
                payload = sresp.json()
                media = payload.get('media') if isinstance(payload, dict) else None
                stream_url = str((media or {}).get('stream') or '').strip()
                if _is_safe_public_https_url(stream_url):
                    self._m3u8url = stream_url
                    self._extra_headers = embed_headers
                    return
                last_err = 'Embed stream API did not return an HTTPS stream URL'
            except Exception as exc:
                last_err = str(exc)

        raise Exception(f'Could not extract 123AV stream URL ({last_err or "unknown error"}): {self._url}')
