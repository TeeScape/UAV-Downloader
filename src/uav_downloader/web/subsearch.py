"""Search the text of Library subtitle sidecars (.srt) and return timed hits.

Matching is NFKC + case-insensitive, and also tries a whitespace-free form so Thai and
Japanese phrases match regardless of spacing. Parsed cues are cached per file by
(mtime, size), so repeated searches only re-read files that changed.
"""
from __future__ import annotations

import re
import threading
import unicodedata
from collections import OrderedDict
from pathlib import Path

MIN_QUERY, MAX_QUERY = 2, 80
MAX_VIDEOS = 50
MAX_HITS_PER_VIDEO = 8
MAX_TOTAL_HITS = 400
MAX_FILE_BYTES = 5 * 1024 * 1024
CACHE_FILES = 3000
LANGS = {'th', 'ja', 'en', 'zh'}
_TIME_RE = re.compile(
    r'(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})')
_TAG_RE = re.compile(r'<[^>]{1,40}>|\{\\[^}]{0,80}\}')


def _norm(text: str) -> str:
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


def _compact(text: str) -> str:
    return ''.join(text.split())


def _secs(h, m, s, ms) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, '0')[:3]) / 1000


def parse_cues(raw: str) -> list[tuple[float, float, str]]:
    """Lenient SRT parse: (start, end, text); malformed blocks are skipped, never raised."""
    text = raw.lstrip('﻿').replace('\r\n', '\n').replace('\r', '\n')
    out = []
    for block in re.split(r'\n[ \t]*\n', text.strip()):
        lines = block.split('\n')
        for i, line in enumerate(lines[:3]):
            m = _TIME_RE.search(line)
            if m:
                body = ' '.join(_TAG_RE.sub('', ln).strip() for ln in lines[i + 1:] if ln.strip())
                if body:
                    out.append((_secs(*m.group(1, 2, 3, 4)), _secs(*m.group(5, 6, 7, 8)), body))
                break
    return out


def _decode(payload: bytes) -> str:
    if payload.startswith((b'\xff\xfe', b'\xfe\xff')):
        return payload.decode('utf-16', 'replace')
    return payload.decode('utf-8-sig', 'replace')


def _lang_group(lang: str) -> str:
    return 'zh' if lang.lower().startswith('zh') else lang.lower()


class SubtitleSearch:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, tuple[tuple, list]] = OrderedDict()

    def _cues(self, rel: str) -> list[tuple[float, float, str, str, str]]:
        """(start, end, text, norm, compact) for one subtitle file; [] if unreadable."""
        p = self.root / rel
        try:
            if not rel or not p.resolve().is_relative_to(self.root):
                return []
            st = p.stat()
        except (OSError, ValueError):
            return []
        key = (st.st_mtime_ns, st.st_size)
        with self._lock:
            hit = self._cache.get(rel)
            if hit and hit[0] == key:
                self._cache.move_to_end(rel)
                return hit[1]
        if st.st_size > MAX_FILE_BYTES or p.is_symlink():
            cues = []
        else:
            try:
                raw = _decode(p.read_bytes())
            except OSError:
                return []
            cues = []
            for s, e, t in parse_cues(raw):
                n = _norm(t)
                cues.append((s, e, t, n, _compact(n)))
        with self._lock:
            self._cache[rel] = (key, cues)
            self._cache.move_to_end(rel)
            while len(self._cache) > CACHE_FILES:
                self._cache.popitem(last=False)
        return cues

    def search(self, videos: list[dict], query, lang: str = '') -> dict:
        if not isinstance(query, str):
            raise ValueError('Query must be text')
        q = _norm(query)
        if not MIN_QUERY <= len(q) <= MAX_QUERY:
            raise ValueError(f'Search for {MIN_QUERY}–{MAX_QUERY} characters')
        if lang and lang not in LANGS:
            raise ValueError('Language must be th, ja, en or zh')
        qc = _compact(q)
        results, total, truncated = [], 0, False
        for v in videos:
            hits = []
            more = False
            for sub in v.get('subtitles') or []:
                sl = _lang_group(str(sub.get('lang') or ''))
                if lang and sl != lang:
                    continue
                for s, e, text, n, c in self._cues(str(sub.get('path') or '')):
                    if q in n or (qc and qc in c):
                        if len(hits) >= MAX_HITS_PER_VIDEO:
                            more = True
                            break
                        hits.append({'start': round(s, 3), 'end': round(e, 3), 'text': text[:300],
                                     'lang': sl, 'sub': sub.get('path')})
            if hits:
                hits.sort(key=lambda h: h['start'])
                total += len(hits)
                results.append({'path': v.get('path'), 'name': v.get('name'), 'code': v.get('code', ''),
                                'hits': hits, 'more': more})
                if len(results) >= MAX_VIDEOS or total >= MAX_TOTAL_HITS:
                    truncated = True
                    break
        return {'query': query.strip(), 'results': results, 'total_hits': total, 'truncated': truncated}
