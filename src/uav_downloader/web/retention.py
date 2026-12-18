"""Retention: free local disk by deleting files that already have a verified copy on Google Drive.

A local file is deleted only when ALL of these hold:
  * retention is enabled (off by default) and the file is older than `days` (mtime),
  * it is not a partial/temp/hidden file and not inside a `uav-*` working folder,
  * `<gdrive>:<folder>/<same relative path>` exists on Drive with exactly the same size.
Drive is checked live with `rclone lsjson` (one call per local directory), so files moved by
Cloud Export, by the PikPak→Drive stream or by a manual `rclone move` all count, and nothing
relies on a local manifest that could be stale. Settings live in state/retention.json.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path
from datetime import datetime
from typing import Callable

INTERVAL_SECONDS = 24 * 3600
FIRST_RUN_DELAY = 30 * 60
MIN_DAYS, MAX_DAYS, DEFAULT_DAYS = 1, 365, 14
SKIP_SUFFIXES = ('.part', '.ytdl', '.tmp', '.partial', '.aria2')
PREVIEW_LIMIT = 200
MTIME_TOLERANCE = 2.0  # seconds; Drive stores ms, rclone copies the local mtime
BUSY_RETRY_SECONDS = 1800


class Busy(ValueError):
    """Background tasks are running or queued; deleting stops (nothing more is deleted)."""


def _skip_dir(name: str) -> bool:
    return name.startswith('.') or name.startswith('uav-')


def _skip_file(name: str) -> bool:
    low = name.lower()
    return name.startswith('.') or low.endswith(SKIP_SUFFIXES) or '.dm_ckpt_' in low


class Retention:
    def __init__(self, state_dir: Path, root: Path, *, notifier=None, history=None,
                 run: Callable = subprocess.run, clock: Callable[[], float] = time.time,
                 is_busy: Callable[[], bool] | None = None, autostart: bool = True):
        self.path = Path(state_dir) / 'retention.json'
        self.root = Path(root).resolve()
        self._notifier = notifier
        self._history = history
        self._run = run
        self._clock = clock
        self._is_busy = is_busy
        self._lock = threading.Lock()
        self._running = False
        self._cfg = {'enabled': False, 'days': DEFAULT_DAYS}
        self._last: dict = {}
        self._last_files: list[dict] = []   # file list of the latest preview (memory only)
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                self._cfg['enabled'] = data.get('enabled') is True
                try:
                    self._cfg['days'] = self._clamp_days(data.get('days', DEFAULT_DAYS))
                except ValueError:
                    pass
                if isinstance(data.get('last'), dict):
                    self._last = data['last']
        except (OSError, ValueError):
            pass
        if autostart:
            threading.Thread(target=self._loop, daemon=True, name='uav-retention').start()

    @staticmethod
    def _clamp_days(v) -> int:
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError('days must be a whole number')
        n = v
        if not MIN_DAYS <= n <= MAX_DAYS:
            raise ValueError(f'days must be between {MIN_DAYS} and {MAX_DAYS}')
        return n

    def _remote_base(self) -> str:
        from . import converter
        return f'{converter.gdrive_remote()}:{converter.default_cloud_folder("gdrive")}'

    def _save_locked(self) -> None:
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps({**self._cfg, 'last': self._last}), encoding='utf-8')
        os.replace(tmp, self.path)

    def status(self) -> dict:
        with self._lock:
            files = list(self._last_files) if self._last.get('mode') == 'preview' else []
            return {**self._cfg, 'running': self._running, 'last': dict(self._last),
                    'files': files, 'remote': self._remote_base()}

    def update(self, data: dict) -> dict:
        if not isinstance(data, dict) or set(data) - {'enabled', 'days'}:
            raise ValueError('Expected {enabled, days}')
        days = self._clamp_days(data['days']) if 'days' in data else None
        if 'enabled' in data and not isinstance(data['enabled'], bool):
            raise ValueError('enabled must be true or false')
        with self._lock:
            old = dict(self._cfg)
            if days is not None:
                self._cfg['days'] = days
            if 'enabled' in data:
                self._cfg['enabled'] = data['enabled']
            try:
                self._save_locked()
            except OSError:
                self._cfg = old
                raise ValueError('Could not save retention settings')
        return self.status()

    # --- scan -------------------------------------------------------------------------
    def _old_files(self, days: int) -> dict[str, list[tuple[Path, int, float]]]:
        """Local candidates grouped by directory relative to root ('' = root)."""
        cutoff = self._clock() - days * 86400
        groups: dict[str, list[tuple[Path, int, float]]] = {}
        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if not _skip_dir(d))
            rel_dir = Path(dirpath).relative_to(self.root).as_posix()
            rel_dir = '' if rel_dir == '.' else rel_dir
            for name in sorted(filenames):
                if _skip_file(name):
                    continue
                p = Path(dirpath) / name
                try:
                    st = p.lstat()
                except OSError:
                    continue
                if p.is_symlink() or not p.is_file() or st.st_mtime > cutoff:
                    continue
                groups.setdefault(rel_dir, []).append((p, st.st_size, st.st_mtime))
        return groups

    def _remote_files(self, rel_dir: str) -> dict[str, tuple[int, float | None]] | None:
        """name -> (size, mtime) of files in the matching Drive folder; None if it can't be listed."""
        from . import converter
        from .library import sanitize_segment
        try:
            parts = [sanitize_segment(p) for p in rel_dir.split('/') if p]
        except ValueError:
            return None
        target = '/'.join([self._remote_base(), *parts]) if parts else self._remote_base()
        try:
            proc = self._run([converter.rclone_bin(), 'lsjson', target, '--files-only', '--no-mimetype'],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             stdin=subprocess.DEVNULL, timeout=180)
        except (subprocess.TimeoutExpired, OSError):
            return None
        if proc.returncode != 0:
            err = proc.stderr.decode('utf-8', 'replace') if isinstance(proc.stderr, bytes) else str(proc.stderr)
            if 'directory not found' in err.lower():
                return {}
            return None
        try:
            items = json.loads(proc.stdout or b'[]')
        except ValueError:
            return None
        out: dict[str, tuple[int, float | None]] = {}
        for i in items:
            if not isinstance(i, dict):
                continue
            try:
                mt = datetime.fromisoformat(str(i.get('ModTime', ''))).timestamp()
            except ValueError:
                mt = None
            out[str(i.get('Name'))] = (int(i.get('Size', -1)), mt)
        return out

    def _claim(self, days: int | None) -> int:
        if days is not None:
            days = self._clamp_days(days)
        with self._lock:
            if self._running:
                raise ValueError('Retention is already running')
            self._running = True
            return days if days is not None else self._cfg['days']

    def scan(self, *, delete: bool, days: int | None = None, claimed: int | None = None) -> dict:
        from . import converter
        from .library import sanitize_segment
        days = claimed if claimed is not None else self._claim(days)
        res = {'at': self._clock(), 'mode': 'delete' if delete else 'preview', 'days': days,
               'checked': 0, 'matched': 0, 'bytes': 0, 'not_on_drive': 0, 'size_mismatch': 0,
               'list_errors': 0, 'deleted': 0, 'freed_bytes': 0, 'files': [], 'error': ''}
        try:
            if not converter.gdrive_available(fresh=True):
                raise ValueError('Google Drive rclone remote is not configured')
            if delete and self._is_busy is not None and self._is_busy():
                res['busy'] = True
                raise Busy('Tasks are running or queued; nothing deleted. Try again when idle')
            for rel_dir, files in self._old_files(days).items():
                remote = self._remote_files(rel_dir)
                res['checked'] += len(files)
                if remote is None:
                    res['list_errors'] += 1
                    continue
                for p, size, mtime in files:
                    hit = remote.get(p.name)
                    if hit is None:
                        try:
                            hit = remote.get(sanitize_segment(p.name))
                        except ValueError:
                            hit = None
                    if hit is None:
                        res['not_on_drive'] += 1
                        continue
                    rsize, rmtime = hit
                    if rsize != size or rmtime is None or abs(rmtime - mtime) > MTIME_TOLERANCE:
                        res['size_mismatch'] += 1
                        continue
                    res['matched'] += 1
                    res['bytes'] += size
                    rel = p.relative_to(self.root).as_posix()
                    if len(res['files']) < PREVIEW_LIMIT:
                        res['files'].append({'path': rel, 'size': size})
                    if delete:
                        # Drive listing is slow: a task may have started since the
                        # check above and be reading this file. Stop deleting then.
                        if self._is_busy is not None and self._is_busy():
                            res['busy'] = True
                            raise Busy('A task started during cleanup; stopped deleting. '
                                       'Try again when idle')
                        try:
                            now = p.stat()
                            if now.st_size == size and abs(now.st_mtime - mtime) <= MTIME_TOLERANCE:
                                p.unlink()
                                res['deleted'] += 1
                                res['freed_bytes'] += size
                        except OSError:
                            pass
            if res['list_errors'] and not res['matched']:
                res['error'] = f"Could not list {res['list_errors']} Drive folder(s)"
        except Exception as exc:
            res['error'] = str(exc)[:200]
        with self._lock:
            self._running = False
            self._last = {k: v for k, v in res.items() if k != 'files'}
            self._last_files = list(res['files'])
            try:
                self._save_locked()
            except OSError:
                pass
        if delete:
            gb = res['freed_bytes'] / 1073741824
            detail = res['error'] or f"{res['deleted']} files · {gb:.1f} GB freed · {res['not_on_drive']} not on Drive"
            # A stop part-way (task started) still logs the files already deleted.
            if self._history is not None and (not res.get('busy') or res['deleted']):
                self._history.record('retention', 'failed' if res['error'] else 'completed',
                                     f'Retention ({days} d)', detail=detail)
            if self._notifier is not None and res['error'] and not res.get('busy'):
                self._notifier.notify('failed', 'Retention cleanup failed', detail)
        return res

    def run_now(self, *, delete: bool, days: int | None = None) -> dict:
        """Start a preview or delete in the background (listing Drive can take minutes); poll
        status() for the result. Preview files appear in status()['files'] once done."""
        claimed = self._claim(days)  # raises if already running / bad days; flag is ours from here
        threading.Thread(target=self.scan, kwargs={'delete': bool(delete), 'claimed': claimed}, daemon=True,
                         name='uav-retention-run').start()
        return {**self.status(), 'running': True}

    def _loop(self) -> None:
        time.sleep(FIRST_RUN_DELAY)
        while True:
            with self._lock:
                enabled = self._cfg['enabled']
            wait = INTERVAL_SECONDS
            if enabled:
                try:
                    res = self.scan(delete=True)
                    if res.get('busy'):
                        wait = BUSY_RETRY_SECONDS
                except ValueError:
                    pass
            time.sleep(wait)
