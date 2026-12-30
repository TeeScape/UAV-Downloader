"""Gzip and ETag support for the web server: less to send, nothing to send twice."""
from __future__ import annotations

import gzip
import hashlib

MIN_GZIP_BYTES = 1024
_TEXT_KINDS = ('text/', 'application/json', 'image/svg+xml')


def accepts_gzip(header: str | None) -> bool:
    """True when an ``Accept-Encoding`` value allows gzip (``gzip;q=0`` does not)."""
    for part in (header or '').lower().split(','):
        name, *params = (p.strip() for p in part.split(';'))
        if name != 'gzip':
            continue
        for param in params:
            if param.startswith('q='):
                try:
                    return float(param[2:]) > 0
                except ValueError:
                    return False
        return True
    return False


def worth_gzip(kind: str, size: int) -> bool:
    return size >= MIN_GZIP_BYTES and kind.startswith(_TEXT_KINDS)


def etag_matches(header: str | None, etag: str) -> bool:
    """Weak comparison of an ``If-None-Match`` value with our ETag."""
    tags = [t.strip().removeprefix('W/') for t in (header or '').split(',')]
    return '*' in tags or etag.removeprefix('W/') in tags


class StaticAsset:
    """A file of the UI, compressed and fingerprinted once when the server starts."""

    def __init__(self, content: str | bytes, kind: str, cache: str = 'no-cache'):
        self.raw = content.encode('utf-8') if isinstance(content, str) else content
        self.kind = kind
        # ``no-cache`` keeps a copy but asks every time, so a deploy shows at once.
        self.cache = cache
        self.etag = 'W/"' + hashlib.sha256(self.raw).hexdigest()[:24] + '"'
        self.gz = gzip.compress(self.raw, 9, mtime=0) if worth_gzip(kind, len(self.raw)) else None
