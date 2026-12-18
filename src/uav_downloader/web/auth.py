"""HTTP Basic Auth credential store (PBKDF2-HMAC-SHA256) and Admin runtime settings."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from typing import Any

_USER_RE = re.compile(r'^[A-Za-z0-9._-]{2,64}$')
_PBKDF2_ITERS = 200_000
_PROXY_SCHEMES = ('http://', 'https://', 'socks5://', 'socks5h://')


def _atomic_write_secret(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=True, indent=2).encode('utf-8')
    tmp = path.with_suffix(path.suffix + '.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def validate_username(value: Any) -> str:
    if not isinstance(value, str) or not _USER_RE.fullmatch(value.strip()):
        raise ValueError('Username must be 2-64 chars (letters, digits, ., _, -)')
    return value.strip()


def validate_password(value: Any) -> str:
    if not isinstance(value, str) or not 8 <= len(value) <= 128 or value.strip() != value:
        raise ValueError('Password must be 8-128 characters with no leading/trailing spaces')
    return value


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, _PBKDF2_ITERS)
    return f'pbkdf2_sha256${_PBKDF2_ITERS}${salt.hex()}${dk.hex()}'


def verify_password_hash(password: str, stored: str) -> bool:
    if not isinstance(password, str) or not isinstance(stored, str):
        return False
    parts = stored.split('$')
    if len(parts) != 4 or parts[0] != 'pbkdf2_sha256':
        return False
    try:
        iters = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected = bytes.fromhex(parts[3])
    except ValueError:
        return False
    if iters < 10_000 or not salt or not expected:
        return False
    actual = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, iters)
    return hmac.compare_digest(actual, expected)


class AuthStore:
    """Thread-safe HTTP Basic Auth credential store persisted in ``<state_dir>/auth.json``."""

    def __init__(
        self,
        state_dir: Path,
        *,
        default_username: str = 'admin',
        default_password: str | None = None,
        legacy_token: str | None = None,
    ):
        self.path = Path(state_dir) / 'auth.json'
        self._lock = threading.RLock()
        self._legacy_digest = (
            hashlib.sha256(legacy_token.encode('utf-8')).digest()
            if legacy_token else None
        )
        self._has_file = False
        self._username = validate_username(default_username or 'admin')
        seed_pw = default_password if default_password else legacy_token
        self._password_hash = hash_password(seed_pw) if seed_pw else ''
        self._updated_at = 0
        # Successful-verification cache: sha256(user\0password) -> expiry (monotonic).
        self._ok_cache: dict[bytes, float] = {}
        self._cred_gen = 0  # bumped on every credential change
        # Failed attempts per client: client -> list of monotonic timestamps.
        self._failures: dict[str, list[float]] = {}
        if os.environ.get('UAV_WEB_RESET_AUTH', '').strip().lower() in {'1', 'true', 'yes', 'on'}:
            if self.path.is_file() and seed_pw:
                try:
                    self.path.unlink()
                    print('UAV_WEB_RESET_AUTH set: removed auth.json, using env credentials.', flush=True)
                except OSError:
                    pass
        self._load()
        if self._has_file:
            print('auth.json found: Admin console credentials override UAV_WEB_USER/UAV_WEB_PASSWORD '
                  '(set UAV_WEB_RESET_AUTH=1 to reset from env).', flush=True)
            # Credentials were rotated in the UI: retire the legacy Bearer token.
            self._legacy_digest = None

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                user = data.get('username')
                pw_hash = data.get('password_hash')
                if isinstance(user, str) and _USER_RE.fullmatch(user) and isinstance(pw_hash, str) and pw_hash.startswith('pbkdf2_sha256$'):
                    with self._lock:
                        self._username = user
                        self._password_hash = pw_hash
                        self._updated_at = int(data.get('updated_at') or 0)
                        self._has_file = True
        except Exception:
            pass

    @property
    def username(self) -> str:
        with self._lock:
            return self._username

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                'username': self._username,
                'auth_mode': 'basic',
                'has_custom_credentials': self._has_file,
                'updated_at': self._updated_at,
            }

    def verify_basic(self, username: str, password: str) -> bool:
        with self._lock:
            expected_user = self._username
            pw_hash = self._password_hash
        user_ok = hmac.compare_digest(username.encode('utf-8'), expected_user.encode('utf-8'))
        pw_ok = verify_password_hash(password, pw_hash) if pw_hash else False
        return bool(user_ok and pw_ok)

    _CACHE_TTL = 300.0
    _FAIL_WINDOW = 60.0
    _FAIL_LIMIT = 10

    def _throttled(self, client: str) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = [t for t in self._failures.get(client, []) if now - t < self._FAIL_WINDOW]
            if hits:
                self._failures[client] = hits
            else:
                self._failures.pop(client, None)
            return len(hits) >= self._FAIL_LIMIT

    def _record_failure(self, client: str) -> None:
        with self._lock:
            if len(self._failures) > 4096:
                self._failures.clear()
            self._failures.setdefault(client, []).append(time.monotonic())

    def _verify_basic_cached(self, user: str, pwd: str, client: str = '') -> bool:
        key = hashlib.sha256(user.encode('utf-8') + b'\0' + pwd.encode('utf-8')).digest()
        now = time.monotonic()
        with self._lock:
            exp = self._ok_cache.get(key)
            if exp is not None and exp > now:
                return True
        if self._throttled(client):
            return False
        with self._lock:
            gen = self._cred_gen
        if not self.verify_basic(user, pwd):
            return False
        with self._lock:
            if gen != self._cred_gen:
                # Credentials changed while we hashed: do not cache (and do
                # not accept) the result checked against the old hash.
                return False
            if len(self._ok_cache) > 64:
                self._ok_cache.clear()
            self._ok_cache[key] = now + self._CACHE_TTL
        return True

    def verify_header(self, auth_header: str, client: str = '') -> tuple[bool, str]:
        """Verify HTTP ``Authorization`` header (Basic Auth primary, optional legacy Bearer)."""
        if not isinstance(auth_header, str) or not auth_header:
            return False, ''
        ok, user = self._verify_header(auth_header, client)
        if not ok and auth_header.startswith(('Basic ', 'Bearer ')):
            self._record_failure(client)
        return ok, user

    def _verify_header(self, auth_header: str, client: str) -> tuple[bool, str]:
        if auth_header.startswith('Basic '):
            b64 = auth_header[6:].strip()
            if not b64 or len(b64) > 1024:
                return False, ''
            try:
                raw = base64.b64decode(b64.encode('ascii'), validate=True).decode('utf-8')
            except Exception:
                return False, ''
            if ':' not in raw:
                return False, ''
            user, pwd = raw.split(':', 1)
            if self._verify_basic_cached(user, pwd, client):
                return True, user
            return False, ''
        with self._lock:
            legacy = self._legacy_digest
        if auth_header.startswith('Bearer ') and legacy is not None:
            supplied = auth_header[7:]
            if hmac.compare_digest(hashlib.sha256(supplied.encode('utf-8')).digest(), legacy):
                return True, self.username
        return False, ''

    def update_credentials(
        self,
        *,
        current_password: str,
        new_username: str | None = None,
        new_password: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(current_password, str) or not current_password:
            raise ValueError('Current password is required')
        with self._lock:
            if not verify_password_hash(current_password, self._password_hash):
                raise ValueError('Current password is incorrect')
            target_user = validate_username(new_username) if (new_username is not None and str(new_username).strip()) else self._username
            if new_password is not None and new_password != '':
                target_hash = hash_password(validate_password(new_password))
            else:
                target_hash = self._password_hash
            now = int(time.time())
            _atomic_write_secret(self.path, {
                'username': target_user,
                'password_hash': target_hash,
                'updated_at': now,
            })
            self._username = target_user
            self._password_hash = target_hash
            self._updated_at = now
            self._has_file = True
            self._legacy_digest = None
            self._cred_gen += 1
            self._ok_cache.clear()
            return self.status()


class AdminRuntimeSettings:
    """Persisted admin runtime settings applied live to process environment."""

    def __init__(self, state_dir: Path):
        self.path = Path(state_dir) / 'admin_settings.json'
        self._lock = threading.RLock()
        # Values from .env / the service environment before any saved override:
        # only settings the admin changed away from these are persisted, so
        # later .env edits to the other keys still take effect.
        self._env_base = self.snapshot()
        self._load_and_apply()

    def _load_and_apply(self) -> None:
        if not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                self._apply_dict(data)
                if data:
                    print(f'[uav-web] admin_settings.json overrides .env for: {", ".join(sorted(data))}',
                          flush=True)
        except Exception:
            pass

    @staticmethod
    def _validate_proxy(val: Any) -> str:
        if not isinstance(val, str):
            raise ValueError('Proxy URL must be a string')
        cleaned = val.strip()
        if not cleaned:
            return ''
        if len(cleaned) > 256 or any(ch.isspace() for ch in cleaned):
            raise ValueError('Invalid proxy URL')
        if not cleaned.startswith(_PROXY_SCHEMES):
            raise ValueError('Proxy URL must start with http://, https://, socks5://, or socks5h://')
        return cleaned

    @staticmethod
    def _apply_dict(data: dict[str, Any]) -> None:
        if 'missav_skip_dead' in data:
            os.environ['UAV_MISSAV_SKIP_DEAD'] = '1' if data['missav_skip_dead'] else '0'
        if 'disk_warn_gb' in data:
            os.environ['UAV_DISK_WARN_GB'] = str(int(data['disk_warn_gb']))
        if 'disk_warn_pct' in data:
            os.environ['UAV_DISK_WARN_PCT'] = str(int(data['disk_warn_pct']))
        if 'proxy_123av' in data:
            os.environ['UAV_123AV_PROXY'] = str(data['proxy_123av'] or '').strip()
            try:
                from uav_downloader.sites.av123 import Site123AV
                with Site123AV._scraper_lock:
                    Site123AV._shared_scraper = None
            except Exception:
                pass
        if 'proxy_supjav' in data:
            os.environ['UAV_SUPJAV_PROXY'] = str(data['proxy_supjav'] or '').strip()
            try:  # the watch-list scraper is cached: rebuild it with the new proxy
                from uav_downloader.sites import supjav as _supjav
                _supjav._browser_scraper = None
            except Exception:
                pass

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            try:
                warn_gb = int(float(os.environ.get('UAV_DISK_WARN_GB', '15') or 15))
            except ValueError:
                warn_gb = 15
            try:
                warn_pct = int(float(os.environ.get('UAV_DISK_WARN_PCT', '85') or 85))
            except ValueError:
                warn_pct = 85
            return {
                'missav_skip_dead': os.environ.get('UAV_MISSAV_SKIP_DEAD', '').strip().lower() in {'1', 'true', 'yes', 'on'},
                'disk_warn_gb': warn_gb,
                'disk_warn_pct': warn_pct,
                'proxy_123av': os.environ.get('UAV_123AV_PROXY', '').strip(),
                'proxy_supjav': os.environ.get('UAV_SUPJAV_PROXY', '').strip(),
            }

    def update(self, raw: dict[str, Any]) -> dict[str, Any]:
        allowed = {'missav_skip_dead', 'disk_warn_gb', 'disk_warn_pct', 'proxy_123av', 'proxy_supjav'}
        if not isinstance(raw, dict) or not raw or not set(raw) <= allowed:
            raise ValueError('Invalid admin runtime settings')
        with self._lock:
            cur = self.snapshot()
            if 'missav_skip_dead' in raw:
                if not isinstance(raw['missav_skip_dead'], bool):
                    raise ValueError('missav_skip_dead must be a boolean')
                cur['missav_skip_dead'] = raw['missav_skip_dead']
            if 'disk_warn_gb' in raw:
                val = raw['disk_warn_gb']
                if isinstance(val, bool) or not isinstance(val, int) or not 1 <= val <= 500:
                    raise ValueError('disk_warn_gb must be an integer between 1 and 500')
                cur['disk_warn_gb'] = val
            if 'disk_warn_pct' in raw:
                val = raw['disk_warn_pct']
                if isinstance(val, bool) or not isinstance(val, int) or not 50 <= val <= 99:
                    raise ValueError('disk_warn_pct must be an integer between 50 and 99')
                cur['disk_warn_pct'] = val
            if 'proxy_123av' in raw:
                cur['proxy_123av'] = self._validate_proxy(raw['proxy_123av'])
            if 'proxy_supjav' in raw:
                cur['proxy_supjav'] = self._validate_proxy(raw['proxy_supjav'])
            changed = {k: v for k, v in cur.items() if v != self._env_base.get(k)}
            _atomic_write_secret(self.path, changed)
            self._apply_dict(cur)
            return self.snapshot()
