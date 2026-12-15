"""Watch lists: poll actress / tag / search listing pages and queue new videos.

A watch stores the listing URL plus a set of video URLs already seen. The first
check after adding only records a baseline (nothing is queued), so adding a
watch never floods the queue with an actress's whole back-catalogue.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlsplit

from uav_downloader.core.video_identity import MISSAV_VIDEO_HOSTS

from .queue import QUALITIES, validate_job

INTERVALS_H = (6, 12, 24)
MAX_WATCHES = 50
MAX_SEEN = 600
MAX_NEW_PER_CHECK = 20
TICK_SECONDS = 60

_JABLE_HOSTS = {'jable.tv', 'fs1.app', 'jablet.com', 'jablet.tv'}
_SUPJAV_HOSTS = {'supjav.com', 'www.supjav.com'}
_HANIME_HOSTS = {'hanime1.me', 'www.hanime1.me'}


def _site_for_host(host: str) -> str | None:
    host = (host or '').casefold()
    if host in _JABLE_HOSTS:
        return 'jable'
    if host in MISSAV_VIDEO_HOSTS:
        return 'missav'
    if host in _SUPJAV_HOSTS:
        return 'supjav'
    if host in _HANIME_HOSTS:
        return 'hanime1'
    return None


def default_fetcher(site: str, url: str) -> list[dict]:
    """Fetch one listing page through the site's own browser class."""
    if site == 'jable':
        from uav_downloader.sites.jabletv import JableTVBrowser as B
    elif site == 'missav':
        from uav_downloader.sites.missav import MissAVBrowser as B
    elif site == 'supjav':
        from uav_downloader.sites.supjav import SupJavBrowser as B
    elif site == 'hanime1':
        from uav_downloader.sites.hanime1 import Hanime1Browser as B
    else:
        raise ValueError('Unsupported site')
    return list(B.fetch_page(url) or [])


def validate_listing_url(url: Any) -> tuple[str, str]:
    if not isinstance(url, str) or not 8 <= len(url) <= 2048 or any(ord(c) < 33 for c in url):
        raise ValueError('Invalid listing URL')
    parts = urlsplit(url)
    if (parts.scheme != 'https' or parts.username or parts.password
            or parts.port not in (None, 443) or parts.fragment):
        raise ValueError('Listing URL must be a plain https:// URL')
    site = _site_for_host(parts.hostname or '')
    if site is None:
        raise ValueError('Supported sites: Jable, MissAV, SupJav, Hanime1')
    return url, site


class WatchManager:
    def __init__(self, state_dir: Path, queue, *, history=None, notifier=None,
                 fetcher: Callable[[str, str], list[dict]] | None = None, autostart: bool = True):
        self.path = Path(state_dir) / 'watch.json'
        self._queue = queue
        self._history = history
        self._notifier = notifier
        self._fetch = fetcher or default_fetcher
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._closed = False
        self._running: set[str] = set()
        self._watches: list[dict] = []
        self._load()
        if autostart:
            threading.Thread(target=self._loop, daemon=True, name='uav-watch').start()

    # ---- persistence ----
    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict) or not isinstance(data.get('watches'), list):
            return
        for w in data['watches'][:MAX_WATCHES]:
            try:
                url, site = validate_listing_url(w.get('url'))
                seen = [s for s in w.get('seen', []) if isinstance(s, str)][-MAX_SEEN:]
                self._watches.append({
                    'id': str(uuid.UUID(w['id'])), 'url': url, 'site': site,
                    'label': str(w.get('label') or '')[:80],
                    'interval_h': w['interval_h'] if w.get('interval_h') in INTERVALS_H else 24,
                    'enabled': bool(w.get('enabled', True)),
                    'resolution': w['resolution'] if w.get('resolution') in QUALITIES else 'highest',
                    'subtitle_mode': w['subtitle_mode'] if w.get('subtitle_mode') in {'none', 'th', 'ja', 'en', 'zh'} else 'none',
                    'last_check': float(w.get('last_check') or 0),
                    'last_status': str(w.get('last_status') or '')[:200],
                    'total_queued': int(w.get('total_queued') or 0),
                    'baseline_done': bool(w.get('baseline_done')),
                    'seen': seen,
                })
            except (KeyError, TypeError, ValueError):
                continue

    def _save_locked(self) -> None:
        payload = json.dumps({'version': 1, 'watches': self._watches}, ensure_ascii=False).encode('utf-8')
        tmp = self.path.with_suffix('.tmp')
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'wb') as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path)

    # ---- public API ----
    def list(self) -> dict:
        with self._lock:
            rows = []
            for w in self._watches:
                row = {k: v for k, v in w.items() if k != 'seen'}
                row['seen_count'] = len(w['seen'])
                row['checking'] = w['id'] in self._running
                row['next_check'] = (w['last_check'] + w['interval_h'] * 3600) if w['enabled'] else 0
                rows.append(row)
            return {'watches': rows, 'intervals': list(INTERVALS_H)}

    def add(self, data: dict) -> dict:
        allowed = {'url', 'label', 'interval_h', 'resolution', 'subtitle_mode'}
        if not isinstance(data, dict) or set(data) - allowed:
            raise ValueError('Unknown watch settings')
        url, site = validate_listing_url(data.get('url'))
        interval = data.get('interval_h', 24)
        resolution = data.get('resolution', 'highest')
        subtitle_mode = data.get('subtitle_mode', 'none')
        label = data.get('label', '')
        if interval not in INTERVALS_H:
            raise ValueError('Interval must be 6, 12 or 24 hours')
        if resolution not in QUALITIES or subtitle_mode not in {'none', 'th', 'ja', 'en', 'zh'}:
            raise ValueError('Invalid quality or subtitle mode')
        if not isinstance(label, str) or len(label) > 80:
            raise ValueError('Label must be at most 80 characters')
        with self._lock:
            if any(w['url'] == url for w in self._watches):
                raise ValueError('This page is already watched')
            if len(self._watches) >= MAX_WATCHES:
                raise ValueError(f'At most {MAX_WATCHES} watches')
            w = {'id': str(uuid.uuid4()), 'url': url, 'site': site,
                 'label': label.strip() or urlsplit(url).path.strip('/').split('/')[-1][:80] or site,
                 'interval_h': interval, 'enabled': True, 'resolution': resolution,
                 'subtitle_mode': subtitle_mode, 'last_check': 0.0, 'last_status': 'Waiting for first check',
                 'total_queued': 0, 'baseline_done': False, 'seen': []}
            self._watches.append(w)
            self._save_locked()
        self._wake.set()
        return self.list()

    def _find(self, identity: Any) -> dict:
        for w in self._watches:
            if w['id'] == identity:
                return w
        raise ValueError('Watch not found')

    def remove(self, identity: Any) -> dict:
        with self._lock:
            w = self._find(identity)
            self._watches.remove(w)
            self._save_locked()
        return self.list()

    def set_enabled(self, identity: Any, enabled: Any) -> dict:
        if type(enabled) is not bool:
            raise ValueError('enabled must be true or false')
        with self._lock:
            self._find(identity)['enabled'] = enabled
            self._save_locked()
        self._wake.set()
        return self.list()

    def check_now(self, identity: Any) -> dict:
        with self._lock:
            w = self._find(identity)
            if w['id'] in self._running:
                raise ValueError('Already checking')
            self._running.add(w['id'])
        threading.Thread(target=self._check_safe, args=(w['id'],), daemon=True, name='uav-watch-check').start()
        return self.list()

    def close(self) -> None:
        self._closed = True
        self._wake.set()

    # ---- checking ----
    def _check_safe(self, identity: str) -> None:
        try:
            self.check(identity)
        finally:
            with self._lock:
                self._running.discard(identity)

    def check(self, identity: str) -> int:
        """Fetch the listing once and queue unseen videos. Returns count queued."""
        with self._lock:
            w = dict(self._find(identity))
        try:
            items = self._fetch(w['site'], w['url'])
            urls: list[str] = []
            for it in items:
                u = it.get('url') if isinstance(it, dict) else None
                if not isinstance(u, str) or not u:
                    continue
                u = urljoin(w['url'], u)
                if u not in urls:
                    urls.append(u)
            error = ''
        except Exception as exc:  # network / mirrors blocked / layout change
            urls, error = [], (type(exc).__name__ + ': ' + str(exc))[:160]

        queued = 0
        with self._lock:
            try:
                live = self._find(identity)
            except ValueError:
                return 0  # removed meanwhile
            live['last_check'] = time.time()
            if error:
                live['last_status'] = 'Check failed — ' + error
                self._save_locked()
                return 0
            seen = set(live['seen'])
            fresh = [u for u in urls if u not in seen]
            first = not live['baseline_done']
            if first:
                live['baseline_done'] = True
                live['last_status'] = f'Baseline saved ({len(urls)} videos on page); new uploads will be queued'
                to_queue = []
            else:
                to_queue = fresh[:MAX_NEW_PER_CHECK]
            live['seen'] = (live['seen'] + fresh)[-MAX_SEEN:]
            settings = {'resolution': live['resolution'], 'subtitle_mode': live['subtitle_mode'],
                        'organize_by_actress': True}
            label, watch_url = live['label'], live['url']
            self._save_locked()

        if to_queue:
            jobs = []
            for u in to_queue:
                try:
                    validate_job({'url': u, **settings})
                    jobs.append({'url': u, **settings})
                except ValueError:
                    continue
            dups = []
            if jobs:
                try:
                    added, dups = self._queue.add_checked(jobs)
                    queued = len(added)
                except ValueError as exc:
                    with self._lock:
                        self._find(identity)['last_status'] = 'Queue refused: ' + str(exc)[:120]
                        self._save_locked()
                    return 0
            with self._lock:
                try:
                    live = self._find(identity)
                    live['total_queued'] += queued
                    live['last_status'] = (f'{queued} new queued' + (f', {len(dups)} duplicate' if dups else '')
                                           if queued or dups else 'No new videos')
                    self._save_locked()
                except ValueError:
                    pass
            if queued:
                if self._history is not None:
                    self._history.record('watch', 'completed', label, detail=f'{queued} new from {watch_url}')
                if self._notifier is not None:
                    self._notifier.notify('watch', f'Watch "{label}": {queued} new video(s) queued', watch_url)
        elif not first:
            with self._lock:
                try:
                    self._find(identity)['last_status'] = 'No new videos'
                    self._save_locked()
                except ValueError:
                    pass
        return queued

    def _due_ids(self) -> list[str]:
        now = time.time()
        with self._lock:
            return [w['id'] for w in self._watches
                    if w['enabled'] and w['id'] not in self._running
                    and now >= w['last_check'] + w['interval_h'] * 3600]

    def _loop(self) -> None:
        while not self._closed:
            for identity in self._due_ids():
                if self._closed:
                    return
                with self._lock:
                    if identity in self._running:
                        continue
                    self._running.add(identity)
                self._check_safe(identity)
            self._wake.wait(TICK_SECONDS)
            self._wake.clear()
