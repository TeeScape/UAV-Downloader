"""Rapidgator Premium downloads through the official API v2.

Only premium accounts are supported: the API hands out a direct download URL,
so there is no countdown or CAPTCHA. Credentials live in state/rapidgator.json
(chmod 600) and are never returned to the browser; the session token is cached
there too and refreshed on 401.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

API_ROOT = 'https://rapidgator.net/api/v2'
HOSTS = frozenset({'rapidgator.net', 'www.rapidgator.net', 'rg.to', 'www.rg.to'})
DEST_FOLDER = 'Rapidgator'
CHUNK = 1024 * 1024
VIDEO_EXTS = frozenset({'.mp4', '.mkv', '.avi', '.mov', '.wmv', '.ts', '.m4v', '.webm', '.flv'})
_FILE_RE = re.compile(r'^/file/([0-9a-fA-F]{32})(?:/[^/]*)?/?$')
_SAFE_NAME_RE = re.compile(r'[\x00-\x1f<>:"/\\|?*]+')

_store: 'RapidgatorStore | None' = None


class RapidgatorError(Exception):
    pass


def file_id_from_url(url: str) -> str | None:
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if (parts.scheme != 'https' or (parts.hostname or '').casefold() not in HOSTS
            or parts.username or parts.password or parts.query or parts.fragment
            or parts.port not in (None, 443)):
        return None
    m = _FILE_RE.match(parts.path)
    return m.group(1).lower() if m else None


def safe_filename(name: str, fallback: str) -> str:
    name = _SAFE_NAME_RE.sub('_', str(name or '')).strip(' .')
    name = name.replace('..', '_')
    return (name or fallback)[:200]


def _http_json(url: str, timeout: float = 30) -> dict:
    req = urllib.request.Request(url, headers={'User-Agent': 'uav-downloader', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(2_000_000)
    except urllib.error.HTTPError as exc:
        body = exc.read(2_000_000)
    except urllib.error.URLError as exc:
        # Never echo the URL: it carries the password/token as query params.
        raise RapidgatorError('Rapidgator unreachable: ' + type(exc.reason).__name__) from None
    try:
        data = json.loads(body.decode('utf-8'))
    except ValueError:
        raise RapidgatorError('Rapidgator returned a non-JSON response') from None
    if not isinstance(data, dict):
        raise RapidgatorError('Unexpected Rapidgator response')
    return data


class RapidgatorStore:
    def __init__(self, state_dir: Path, *, http_json: Callable[[str], dict] | None = None):
        self.path = Path(state_dir) / 'rapidgator.json'
        self._lock = threading.Lock()
        self._http = http_json or _http_json
        self._data: dict[str, Any] = {}
        try:
            loaded = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(loaded, dict):
                self._data = loaded
        except (OSError, ValueError):
            pass

    # ---- persistence ----
    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(self._data, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path)
        if os.name != 'nt':
            os.chmod(self.path, 0o600)

    def status(self) -> dict:
        with self._lock:
            d = dict(self._data)
        login = str(d.get('login') or '')
        masked = (login[:2] + '***' + login[login.find('@'):]) if '@' in login else (login[:2] + '***' if login else '')
        return {
            'configured': bool(login and d.get('password')),
            'login_masked': masked,
            'is_premium': d.get('is_premium'),
            'traffic_left': d.get('traffic_left'),
            'premium_end': d.get('premium_end'),
            'checked_at': d.get('checked_at', 0),
            'last_error': d.get('last_error', ''),
        }

    def update(self, data: Any) -> dict:
        if not isinstance(data, dict) or set(data) - {'login', 'password', 'clear'}:
            raise ValueError('Expected login and password')
        with self._lock:
            if data.get('clear') is True:
                self._data = {}
                self._save_locked()
                return self.status()
            login, password = data.get('login'), data.get('password')
            if not isinstance(login, str) or not 3 <= len(login.strip()) <= 200:
                raise ValueError('Enter your Rapidgator login (email)')
            if password is not None and (not isinstance(password, str) or len(password) > 200):
                raise ValueError('Invalid password')
            if not password and not self._data.get('password'):
                raise ValueError('Enter your Rapidgator password')
            self._data['login'] = login.strip()
            if password:
                self._data['password'] = password
            self._data.pop('token', None)
            self._save_locked()
        self.login()  # verify now so the UI shows premium status / errors
        return self.status()

    # ---- API ----
    def _api(self, method: str, **params: str) -> dict:
        data = self._http(f'{API_ROOT}/{method}?{urllib.parse.urlencode(params)}')
        status = data.get('status')
        if status != 200:
            detail = str(data.get('details') or f'HTTP {status}')[:160]
            err = RapidgatorError(detail)
            err.status = status  # type: ignore[attr-defined]
            raise err
        resp = data.get('response')
        if not isinstance(resp, dict):
            raise RapidgatorError('Unexpected Rapidgator response')
        return resp

    def login(self) -> str:
        with self._lock:
            login, password = self._data.get('login'), self._data.get('password')
        if not login or not password:
            raise RapidgatorError('Rapidgator account not set — add it in Admin › Network & Downloads')
        try:
            resp = self._api('user/login', login=login, password=password)
        except RapidgatorError as exc:
            with self._lock:
                self._data['last_error'] = 'Login failed: ' + str(exc)
                self._data['checked_at'] = time.time()
                self._save_locked()
            raise RapidgatorError('Rapidgator login failed: ' + str(exc)) from None
        token = str(resp.get('token') or '')
        user = resp.get('user') if isinstance(resp.get('user'), dict) else {}
        traffic = user.get('traffic') if isinstance(user.get('traffic'), dict) else {}
        premium = bool(user.get('is_premium'))
        with self._lock:
            self._data.update(token=token, is_premium=premium, traffic_left=traffic.get('left'),
                              premium_end=user.get('premium_end_time'), checked_at=time.time(),
                              last_error='' if premium else 'Account is not premium')
            self._save_locked()
        if not token:
            raise RapidgatorError('Rapidgator login returned no token')
        if not premium:
            raise RapidgatorError('Rapidgator account is not premium; free downloads (CAPTCHA) are not supported')
        return token

    def _with_token(self, method: str, **params: str) -> dict:
        with self._lock:
            token = self._data.get('token')
        for attempt in range(2):
            if not token:
                token = self.login()
            try:
                return self._api(method, token=token, **params)
            except RapidgatorError as exc:
                if getattr(exc, 'status', None) == 401 and attempt == 0:
                    token = None
                    continue
                raise
        raise RapidgatorError('Rapidgator session expired')

    def file_info(self, file_id: str) -> dict:
        resp = self._with_token('file/info', file_id=file_id)
        f = resp.get('file') if isinstance(resp.get('file'), dict) else {}
        return {'name': str(f.get('name') or ''), 'size': int(f.get('size') or 0)}

    def download_url(self, file_id: str) -> str:
        url = str(self._with_token('file/download', file_id=file_id).get('download_url') or '')
        if not url.startswith('https://'):
            raise RapidgatorError('Rapidgator gave no download link')
        return url


def configure(state_dir: Path) -> RapidgatorStore:
    global _store
    _store = RapidgatorStore(state_dir)
    return _store


def get_store() -> RapidgatorStore:
    if _store is None:
        raise RapidgatorError('Rapidgator is not configured on this server')
    return _store


def _open_stream(url: str, start: int, timeout: float = 60):
    headers = {'User-Agent': 'uav-downloader'}
    if start:
        headers['Range'] = f'bytes={start}-'
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout)


def run_download(job: dict, root: Path, cancel: threading.Event, progress,
                 *, store: RapidgatorStore | None = None, opener=_open_stream) -> bool:
    """Download one Rapidgator file into <root>/Rapidgator/, resuming a .part file."""
    file_id = file_id_from_url(job['url'])
    if not file_id:
        raise ValueError('Invalid Rapidgator file URL')
    store = store or get_store()
    progress(0, 0, 0, 'preparing')
    info = store.file_info(file_id)
    name = safe_filename(info['name'], file_id)
    dest_dir = (Path(root) / DEST_FOLDER).resolve()
    if not dest_dir.is_relative_to(Path(root).resolve()):
        raise ValueError('Destination escaped download root')
    dest_dir.mkdir(parents=True, exist_ok=True)
    final = dest_dir / name
    if final.exists() and info['size'] and final.stat().st_size == info['size']:
        progress(info['size'], info['size'], 0, 'bytes')
        progress(100, 100, 0, 'output:' + final.relative_to(Path(root).resolve()).as_posix())
        job['_rg_output'] = str(final)
        return True
    if final.exists():
        # A different file already has this name: never overwrite it.
        final = dest_dir / f'{Path(name).stem}_{file_id}{Path(name).suffix}'
    # Key the partial file by file id, so a same-name upload never resumes
    # (splices) another file's bytes.
    part = dest_dir / f'.{file_id}.{name}.part'
    have = part.stat().st_size if part.exists() else 0
    total = info['size']
    if total and have > total:
        part.unlink()
        have = 0
    if not (total and have == total):  # a complete .part only needs renaming
        url = store.download_url(file_id)
        limit = float(job.get('speed_limit_mib') or 0) * 1024 * 1024
        with opener(url, have) as resp:
            if have and getattr(resp, 'status', 200) != 206:
                have = 0  # server ignored Range: restart cleanly
            total = total or (have + int(resp.headers.get('Content-Length') or 0))
            mode = 'ab' if have else 'wb'
            started, done_at_start = time.monotonic(), have
            last_tick = 0.0
            with open(part, mode) as out:
                while True:
                    if cancel.is_set():
                        return False
                    chunk = resp.read(CHUNK)
                    if not chunk:
                        break
                    out.write(chunk)
                    have += len(chunk)
                    now = time.monotonic()
                    elapsed = max(now - started, 1e-6)
                    speed = (have - done_at_start) / elapsed
                    if limit and speed > limit:
                        time.sleep(min(1.0, (have - done_at_start) / limit - elapsed))
                    if now - last_tick >= 0.5:
                        progress(have, total or have, speed, 'bytes')
                        last_tick = now
    if total and have != total:
        raise RapidgatorError(f'Incomplete download ({have} of {total} bytes); retry resumes')
    os.replace(part, final)
    progress(have, have, 0, 'bytes')
    progress(100, 100, 0, 'output:' + final.relative_to(Path(root).resolve()).as_posix())
    job['_rg_output'] = str(final)
    return True
