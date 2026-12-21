"""One place that decides what an error looks like to a client and to the log.

Clients only ever see :func:`public_error` text: secrets are masked and absolute
filesystem paths are cut to their last segment. The server log (journald via
stderr) keeps full paths and tracebacks but never credentials. Anything not
mapped by :func:`map_exception` becomes a 500 with a short reference id that is
also written to the log, so an operator can find the traceback.
"""
from __future__ import annotations

import logging
import os
import re
import secrets
import sys

from uav_downloader.core.storage import StorageWriteError

LOGGER_NAME = 'uav_downloader'
REDACTED = '[redacted]'
PUBLIC_LIMIT = 300
LOG_LIMIT = 20000

_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Header lines such as "Authorization: Bearer abc" or "X-Api-Key=abc".
    (re.compile(r'(?i)\b((?:proxy-)?authorization|x-api-key|api-key|cookie|set-cookie)(\s*[:=]\s*)'
                r'(?:(?:bearer|basic|token)\s+)?[^\s,;"\'}]+'), r'\1\2' + REDACTED),
    (re.compile(r'(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}'), r'\1 ' + REDACTED),
    # URL credentials (user and password before the '@' of a URL).
    (re.compile(r'(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@'), r'\1' + REDACTED + '@'),
    # Secret-looking query parameters.
    (re.compile(r'(?i)([?&;](?:api[_-]?key|key|token|access_token|refresh_token|auth|sig|signature'
                r'|password|passwd|pass|secret|client_secret)=)[^&\s"\'#]+'), r'\1' + REDACTED),
    # JSON / kwargs style key-value pairs whose key names a secret.
    (re.compile(r'(?i)(["\']?\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret'
                r'|password|passwd|secret|token)\b["\']?\s*[:=]\s*["\']?)[^"\'\s,}&]+'), r'\1' + REDACTED),
    # Webhook URLs carry their secret in the path.
    (re.compile(r'(?i)(discord(?:app)?\.com/api/webhooks/\d+/)[\w-]+'), r'\1' + REDACTED),
    (re.compile(r'(?i)(hooks\.slack\.com/services/)[\w/-]+'), r'\1' + REDACTED),
    (re.compile(r'(?i)(api\.telegram\.org/bot)[^/\s]+'), r'\1' + REDACTED),
    # Bare provider keys and bot tokens.
    (re.compile(r'\b(?:sk|gsk|xai|sk-proj|sk-ant)[-_][A-Za-z0-9_-]{16,}'), REDACTED),
    (re.compile(r'\b\d{6,12}:[A-Za-z0-9_-]{30,}\b'), REDACTED),
    (re.compile(r'\bAIza[0-9A-Za-z_-]{30,}'), REDACTED),
    (re.compile(r'\bya29\.[0-9A-Za-z_.-]{20,}'), REDACTED),
)

# An absolute POSIX path with at least two segments that is not part of a URL
# (no word char, ':', '/', '.', '~' or '-' just before it). /api/... routes stay.
_POSIX_PATH = re.compile(r'(?<![\w:/.~-])/(?!api/)(?:[^\s/\'"`<>|,;()\[\]]+/)+[^\s/\'"`<>|,;()\[\]]*')
_WIN_PATH = re.compile(r'\b[A-Za-z]:\\(?:[^\s\\\'"`<>|]+\\)*[^\s\\\'"`<>|]*')


def _short_path(match: re.Match[str]) -> str:
    text = match.group(0)
    tail = re.split(r'[\\/]', text.rstrip('/\\'))[-1]
    return f'…/{tail}' if tail else '…'


def redact(text: object, *, paths: bool = True, limit: int | None = PUBLIC_LIMIT) -> str:
    """Mask secrets (and, with ``paths``, absolute paths) in ``text``."""
    try:
        out = '' if text is None else str(text)
    except Exception:  # a broken __str__ must not break the error path itself
        out = f'<unprintable {type(text).__name__}>'
    for pattern, repl in _SECRET_PATTERNS:
        out = pattern.sub(repl, out)
    if paths:
        out = _POSIX_PATH.sub(_short_path, out)
        out = _WIN_PATH.sub(_short_path, out)
    out = out.strip()
    if limit is not None and len(out) > limit:
        out = out[:max(0, limit - 1)].rstrip() + '…'
    return out


def public_error(exc: BaseException | object, fallback: str, *, limit: int = PUBLIC_LIMIT) -> str:
    """Client-safe one-line message for ``exc``; ``fallback`` when it says nothing."""
    msg = redact(exc, limit=limit)
    first = msg.splitlines()[0].strip() if msg else ''
    return first or fallback


def new_ref() -> str:
    return secrets.token_hex(4)


def map_exception(exc: BaseException) -> tuple[int, str, bool]:
    """HTTP status, client message and whether to log a traceback for ``exc``.

    Statuses and messages for the known cases match what the server always sent.
    """
    if isinstance(exc, FileNotFoundError):
        return 404, 'File not found', False
    if isinstance(exc, KeyError):
        return 404, 'Job not found', False
    if isinstance(exc, StorageWriteError):
        return 503, 'Storage failed; queue halted. Check disk health before resuming.', True
    if isinstance(exc, (ValueError, UnicodeError, TypeError, RecursionError)):
        msg = public_error(exc, '', limit=10_000)
        if not msg or len(msg) > 200:
            msg = 'Invalid request or unsupported URL/settings'
        return 400, msg, False
    if isinstance(exc, OSError):
        return 503, 'I/O unavailable', True
    return 500, 'Internal error', True


class RedactingFormatter(logging.Formatter):
    """Formats normally, then masks credentials in the whole line and traceback."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record), paths=False, limit=LOG_LIMIT)


def get_logger(name: str = '') -> logging.Logger:
    return logging.getLogger(f'{LOGGER_NAME}.{name}' if name else LOGGER_NAME)


def setup_logging(level: str | int | None = None, stream=None) -> logging.Logger:
    """Attach one redacting stderr handler to the package logger (idempotent)."""
    logger = logging.getLogger(LOGGER_NAME)
    raw = level if level is not None else os.environ.get('UAV_LOG_LEVEL', 'INFO')
    resolved = logging.getLevelName(str(raw).upper()) if isinstance(raw, str) else raw
    logger.setLevel(resolved if isinstance(resolved, int) else logging.INFO)
    for handler in logger.handlers:
        if getattr(handler, '_uav_redacting', False):
            return logger
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(RedactingFormatter('%(levelname)s %(name)s: %(message)s'))
    handler._uav_redacting = True  # type: ignore[attr-defined]
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def log_failure(logger: logging.Logger, what: str, exc: BaseException, *,
                ref: str | None = None, traceback: bool = True) -> str:
    """Log ``exc`` under a reference id (with its traceback unless told not to); return the id."""
    ref = ref or new_ref()
    logger.log(logging.ERROR if traceback else logging.WARNING,
               '%s [ref %s] %s: %s', what, ref, type(exc).__name__,
               redact(exc, paths=False, limit=2000),
               exc_info=(type(exc), exc, exc.__traceback__) if traceback else None)
    return ref
