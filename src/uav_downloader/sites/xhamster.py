"""Downloader adapter for xhamster.com video pages."""

from __future__ import annotations

import hashlib
import json
import re

import requests
from bs4 import BeautifulSoup

try:
    from curl_cffi import requests as cffi_requests
except ImportError:
    cffi_requests = None

from uav_downloader.core import config
from uav_downloader.sites.av123 import _is_safe_public_https_url
from uav_downloader.sites.base import M3U8Crawler, MirrorsBlockedError

XHAMSTER_HOSTS = frozenset({'xhamster.com', 'www.xhamster.com'})

# The page offers one codec, chosen by browser: Chrome gets AV1 and Safari H.265, both in fMP4
# pieces, which the shared downloader cannot join. This older Edge gets H.264 in MPEG-TS, up to
# 1080p, which also plays everywhere.
_IMPERSONATE = 'edge101'
_USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
               'Chrome/101.0.4951.64 Safari/537.36 Edg/101.0.1210.47')
_INITIALS_RE = re.compile(r'window\.initials\s*=\s*')


def parse_xhamster_page(html_text: str) -> tuple[str, list[str], str, str]:
    """(title, performers, cover URL, stream URL) of a video page; '' for what is not there."""
    soup = BeautifulSoup(html_text or '', 'html.parser')

    def meta(name: str) -> str:
        tag = soup.find('meta', attrs={'property': name})
        return str(tag.get('content') or '').strip() if tag else ''

    data = {}
    found = _INITIALS_RE.search(html_text or '')
    if found:
        try:
            data = json.JSONDecoder().raw_decode(html_text, found.end())[0]
        except ValueError:
            pass
    data = data if isinstance(data, dict) else {}
    video = data.get('videoModel')
    title = str((video if isinstance(video, dict) else {}).get('title') or '').strip() or meta('og:title')
    component = data.get('videoTagsComponent')
    tags = component.get('tags') if isinstance(component, dict) else None
    performers = [str(tag.get('name') or '').strip() for tag in (tags if isinstance(tags, list) else [])
                  if isinstance(tag, dict) and tag.get('isPornstar')]
    stream = next((str(link['href']) for link in soup.select('link[rel~="preload"][as="fetch"][href]')
                   if '.m3u8' in link['href']), '')
    return title, list(dict.fromkeys(p for p in performers if p)), meta('og:image'), stream


class SiteXHamster(M3U8Crawler):
    """Downloader for xhamster.com."""

    segment_worker_cap = 8

    # The ID ends the address: xhML0Gw, or only digits for older videos.
    website_pattern = r'https://(?:www\.)?xhamster\.com/videos/(?:[a-z0-9-]+-)?(xh[a-z0-9]{4,12}|\d{4,12})/?$'
    website_dirname_pattern = website_pattern

    @classmethod
    def validate_url(cls, url):
        if not isinstance(url, str) or len(url) > 2048:
            return None
        return super().validate_url(url)

    @staticmethod
    def _get_page(url):
        options = {'headers': {'Accept-Language': 'en-US,en;q=0.9'}, 'timeout': 20,
                   **config.proxy_request_kwargs()}
        if cffi_requests is not None:
            return cffi_requests.get(url, impersonate=_IMPERSONATE, **options)
        options['headers']['User-Agent'] = _USER_AGENT
        return requests.get(url, **options)

    def get_url_infos(self):
        resp = self._get_page(self._url)
        if resp.status_code in (403, 429, 503):
            raise MirrorsBlockedError(f'xHamster blocked request (HTTP {resp.status_code})')
        if resp.status_code != 200:
            raise Exception(f'Failed to load xHamster page (HTTP {resp.status_code}): {self._url}')
        title, performers, cover, stream = parse_xhamster_page(resp.text)
        if not _is_safe_public_https_url(stream):
            raise Exception(f'No playable source found on xHamster page: {self._url}')
        # Titles repeat between videos, and a file that exists counts as downloaded: add the ID.
        self._targetName = f'{title} {self._dirName}'.strip()
        self._actresses = performers
        if _is_safe_public_https_url(cover):
            self._imageUrl = cover
        self._m3u8url = stream

    def _load_m3u8(self, url):
        playlist = super()._load_m3u8(url)
        if any(getattr(seg, 'init_section', None) for seg in playlist.segments):
            raise Exception(f'No playable source found in H.264 on xHamster: {self._url}')
        return playlist

    def _create_m3u8(self):
        super()._create_m3u8()
        # The signature is part of the path here and new on each visit. Leave it out, or a retry
        # would throw away the segments that are already saved.
        rows = [re.sub(r'^https://[^/]+/[^/]+/', '', url) for url in self._tsList]
        self._playlist_fingerprint = hashlib.sha256(
            json.dumps([type(self).__name__, self._dirName, self._resolution_pref, rows]).encode()).hexdigest()
