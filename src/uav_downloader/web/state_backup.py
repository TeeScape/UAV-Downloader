"""Daily backup of non-secret state/ files to Google Drive via rclone.

Allowlist only: credentials (auth.json, groq_settings.json, translation_llm.json, notify.json,
rapidgator.json) never leave the server, and proxy values in admin_settings.json are blanked
because a proxy URL can carry user:pass. Archives go to <gdrive>:<UAV_STATE_BACKUP_FOLDER>
(default uav-state-backup) as state-YYYYmmdd-HHMMSS.tar.gz; older than KEEP_DAYS are pruned.
"""
from __future__ import annotations

import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

INCLUDE = ('queue.json', 'history.jsonl', 'tasks.json', 'watch.json', 'admin_settings.json',
           'health.json', 'disk_history.json', 'glossary.json', 'retention.json', 'library_tags.json', 'tasks_paused.json')
SECRET_FILES = ('auth.json', 'groq_settings.json', 'translation_llm.json', 'notify.json', 'rapidgator.json')
KEEP_DAYS = 14
INTERVAL_SECONDS = 24 * 3600
FIRST_RUN_DELAY = 20 * 60
RETRY_DELAYS = (30 * 60, 2 * 3600)  # after a failed run, then back to daily
_FOLDER_RE = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_ .-]{0,80}(/[A-Za-z0-9_][A-Za-z0-9_ .-]{0,80}){0,4}$')


def backup_folder() -> str:
    raw = os.environ.get('UAV_STATE_BACKUP_FOLDER', '').strip().strip('/') or 'uav-state-backup'
    return raw if _FOLDER_RE.match(raw) and '..' not in raw else 'uav-state-backup'


def _scrub_admin(raw: bytes) -> bytes:
    data = json.loads(raw.decode('utf-8'))
    if isinstance(data, dict):
        for k in list(data):
            if 'proxy' in k.lower() or any(w in k.lower() for w in ('password', 'token', 'secret', 'key')):
                data[k] = ''
    return json.dumps(data).encode('utf-8')


def build_archive(state_dir: Path, dest: Path) -> list[str]:
    """Write a tar.gz of allowlisted files; returns the names included."""
    names = []
    with tarfile.open(dest, 'w:gz') as tar:
        for name in INCLUDE:
            p = Path(state_dir) / name
            if not p.is_file() or p.is_symlink():
                continue
            raw = p.read_bytes()
            if name == 'admin_settings.json':
                try:
                    raw = _scrub_admin(raw)
                except (ValueError, UnicodeDecodeError):
                    continue
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = len(raw), int(p.stat().st_mtime), 0o600
            tar.addfile(info, io.BytesIO(raw))
            names.append(name)
    return names


class StateBackup:
    def __init__(self, state_dir: Path, *, notifier=None, history=None,
                 run: Callable = subprocess.run, clock: Callable[[], float] = time.time,
                 autostart: bool = True):
        self.state_dir = Path(state_dir)
        self.path = self.state_dir / 'backup.json'
        self._notifier = notifier
        self._history = history
        self._run = run
        self._clock = clock
        self._lock = threading.Lock()
        self._running = False
        self._state: dict = {'last_run': 0, 'ok': None, 'detail': '', 'remote': ''}
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                self._state.update({k: data[k] for k in self._state if k in data})
        except (OSError, ValueError):
            pass
        if autostart:
            threading.Thread(target=self._loop, daemon=True, name='uav-state-backup').start()

    def status(self) -> dict:
        with self._lock:
            out = dict(self._state, running=self._running)
        out['next_run'] = out['last_run'] + INTERVAL_SECONDS if out['last_run'] else 0
        return out

    def health(self) -> tuple[str, str]:
        """Row for the daily self-test."""
        st = self.status()
        if st['ok'] is None:
            return 'skip', st['detail'] or 'No backup yet'
        age_h = (self._clock() - st['last_run']) / 3600
        if not st['ok']:
            return 'fail', st['detail']
        if age_h > 48:
            return 'fail', f'Last backup {age_h:.0f} h ago'
        return 'ok', f"{st['detail']} · {age_h:.0f} h ago"

    def _rclone(self, *args: str, timeout: float = 120) -> subprocess.CompletedProcess:
        from . import converter
        return self._run([converter.rclone_bin(), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         stdin=subprocess.DEVNULL, timeout=timeout)

    def run(self) -> dict:
        from . import converter
        with self._lock:
            if self._running:
                return dict(self._state)
            self._running = True
        ok, detail, remote = False, '', ''
        try:
            if not converter.gdrive_available(fresh=True):
                ok, detail = None, 'Google Drive rclone remote not configured'
            else:
                with tempfile.TemporaryDirectory(prefix='uav-state-') as tmp:
                    stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(self._clock()))
                    arc = Path(tmp) / f'state-{stamp}.tar.gz'
                    names = build_archive(self.state_dir, arc)
                    remote = f'{converter.gdrive_remote()}:{backup_folder()}/{arc.name}'
                    proc = self._rclone('copyto', str(arc), remote)
                    if proc.returncode != 0:
                        err = [ln for ln in proc.stderr.decode('utf-8', 'replace').splitlines() if ln.strip()]
                        detail = 'Upload failed: ' + (err[-1][-180:] if err else f'rclone exit {proc.returncode}')
                    else:
                        ok = True
                        detail = f'{len(names)} files · {arc.stat().st_size / 1024:.0f} KB'
                        self._rclone('delete', f'{converter.gdrive_remote()}:{backup_folder()}',
                                     '--min-age', f'{KEEP_DAYS}d', '--include', 'state-*.tar.gz')
        except Exception as exc:
            detail = f'{type(exc).__name__}: {exc}'[:200]
        with self._lock:
            was_ok = self._state.get('ok')
            self._state.update(last_run=self._clock(), ok=ok, detail=detail, remote=remote if ok else '')
            self._running = False
            try:
                tmpf = self.path.with_suffix('.tmp')
                tmpf.write_text(json.dumps(self._state), encoding='utf-8')
                os.replace(tmpf, self.path)
            except OSError:
                pass
            out = dict(self._state)
        if ok is not None:
            if self._history is not None:
                self._history.record('backup', 'completed' if ok else 'failed', 'State backup to Drive', detail=detail)
            if self._notifier is not None and ok is False and was_ok is not False:
                self._notifier.notify('failed', 'State backup to Drive FAILED', detail)
        return out

    def run_now(self) -> dict:
        with self._lock:
            if self._running:
                raise ValueError('Backup already running')
        threading.Thread(target=self.run, daemon=True, name='uav-state-backup-run').start()
        return self.status()

    def _loop(self) -> None:
        last = float(self._state.get('last_run') or 0)
        wait = INTERVAL_SECONDS if self._state.get('ok') is not False else RETRY_DELAYS[0]
        delay = max(FIRST_RUN_DELAY, last + wait - self._clock()) if last else FIRST_RUN_DELAY
        failures = 0
        while True:
            time.sleep(delay)
            failures = failures + 1 if self.run()['ok'] is False else 0
            delay = self._next_delay(failures)

    @staticmethod
    def _next_delay(failures: int) -> float:
        """Drive timeouts are usually brief: retry twice before waiting a full day."""
        return RETRY_DELAYS[failures - 1] if 0 < failures <= len(RETRY_DELAYS) else INTERVAL_SECONDS
