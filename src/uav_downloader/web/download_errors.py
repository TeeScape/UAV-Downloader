"""Say why a download failed, in plain English, without quoting the exception.

Site adapters raise bare exceptions whose text can hold request URLs, signed stream links or
Chinese wording meant for the desktop app. Only fixed sentences, HTTP status codes and segment
counts leave this module; the full (secret-masked) text goes to the server log.
"""
from __future__ import annotations

import re

from uav_downloader.sites.base import DownloadIncompleteError, MirrorsBlockedError

from .errors import public_error
from .rapidgator import RapidgatorError

_HTTP_RE = re.compile(r'\bHTTP (\d{3}(?:/\d{3})*)\b')
_NO_VIDEO_RE = re.compile(
    r'No playable source|Could not find m3u8|Could not extract|did not return an HTTPS stream'
    r'|頁面解析失敗|m3u8 內容無效|無有效片段|沒有可用|無可用下載來源')
_KEY_RE = re.compile(r'AES 金鑰取得失敗')
_ENCRYPTION_RE = re.compile(r'Unsupported HLS encryption|Invalid HLS AES-128 IV')
_NETWORK_RE = re.compile(r'Network/proxy connection failed|連線中斷|連線提前結束')


def _chain(exc: BaseException):
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


def _http_reason(codes: str) -> str:
    found = {int(c) for c in codes.split('/')}
    if found <= {404, 410}:
        return f'The site has no such video (HTTP {codes}); it may have been removed'
    if 429 in found:
        return f'The site says there were too many requests (HTTP {codes}); try again later'
    if found & {401, 403}:
        return f'The site refused the request (HTTP {codes}); try again later or from another IP address'
    if all(c >= 500 for c in found):
        return f'The site is having problems (HTTP {codes}); try again later'
    return f'The site answered with an error (HTTP {codes})'


def _incomplete(exc: DownloadIncompleteError) -> str:
    n = exc.remaining_segments
    codes = sorted(set(_HTTP_RE.findall(str(exc))))
    why = f' (HTTP {"/".join(codes)})' if codes else ''
    return (f'{n} video segment{"" if n == 1 else "s"} could not be downloaded{why}; '
            'Retry continues from what is already saved')


def download_reason(exc: BaseException) -> str:
    """One sentence for the job card, History and alerts."""
    text = str(exc)
    if isinstance(exc, DownloadIncompleteError):
        return _incomplete(exc)
    if isinstance(exc, RapidgatorError):  # written for users by our own client
        return public_error(exc, 'Rapidgator failed', limit=200)
    http = _HTTP_RE.search(text)
    if isinstance(exc, MirrorsBlockedError):
        return ('The site blocked this server' + (f' (HTTP {http.group(1)})' if http else '')
                + '; try again later or from another IP address')
    if http:
        return _http_reason(http.group(1))
    if _KEY_RE.search(text):
        return "Could not get the video's decryption key; try again later"
    if _ENCRYPTION_RE.search(text):
        return 'The video uses an encryption that is not supported'
    if _NO_VIDEO_RE.search(text):
        return 'No playable video was found on the page; it may have been removed or the site has changed'
    names = [c.__name__ for e in _chain(exc) for c in type(e).__mro__]
    if any('Timeout' in n for n in names):
        return 'The site did not answer in time; try again later'
    if _NETWORK_RE.search(text) or any(
            n in {'ConnectionError', 'ProxyError', 'SSLError', 'gaierror'} for n in names):
        return 'Could not reach the site; check the network or proxy'
    if text == 'merge/publish failed':
        return 'The downloaded segments could not be joined into a video'
    return f'Unexpected error ({type(exc).__name__[:60]})'
