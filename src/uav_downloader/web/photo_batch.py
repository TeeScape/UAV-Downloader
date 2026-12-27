"""One History row and one alert for a run of pictures sent to the cloud.

A picture set is often hundreds of files. A row and an alert for each would push the download
history out of its 1,000-row log and flood the chat, so a runner adds each result here and
calls `flush()` when the next queued item is not a picture.
"""
from __future__ import annotations

import threading

from .errors import get_logger, log_failure

_log = get_logger('web.photos')


class PhotoBatch:
    def __init__(self, kind: str, notifier=None, history=None):
        self._kind, self._notifier, self._history = kind, notifier, history
        self._lock = threading.Lock()
        self._reset()

    def _reset(self) -> None:
        self._where, self._first = '', ''
        self._sent = self._size = self._failed = self._already = 0
        self._error, self._cancelled = '', False

    def _add(self, where: str, name: str, **changes) -> None:
        with self._lock:
            if self._first and where != self._where:
                self._flush_locked()
            self._where, self._first = where, self._first or name
            for key, value in changes.items():
                setattr(self, key, value(getattr(self, key)))

    def sent(self, where: str, name: str, size: int = 0) -> None:
        self._add(where, name, _sent=lambda n: n + 1, _size=lambda n: n + size)

    def already(self, where: str, name: str) -> None:
        self._add(where, name, _already=lambda n: n + 1)

    def failed(self, where: str, name: str, reason: str) -> None:
        self._add(where, name, _failed=lambda n: n + 1, _error=lambda e: e or f'{name}: {reason}')

    def cancelled(self, where: str, name: str) -> None:
        self._add(where, name, _cancelled=lambda _: True)

    def flush(self) -> None:
        with self._lock:
            self._flush_locked()

    def _flush_locked(self) -> None:
        if not self._first:
            return
        total = self._sent + self._already + self._failed + self._cancelled
        name = self._first if total == 1 else f'{self._first} and {total - 1} more'
        detail = f'{self._sent} image{"" if self._sent == 1 else "s"} → {self._where}'
        if self._already:
            detail += f' · {self._already} already there'
        if self._failed:
            detail += f' · {self._failed} failed ({self._error})'
        if self._cancelled:
            detail += ' · cancelled by user'
        status = 'failed' if self._failed else 'cancelled' if self._cancelled else 'completed'
        size, sent, cancelled = self._size, self._sent, self._cancelled
        self._reset()
        try:
            if self._history:
                self._history.record(self._kind, status, name, detail=detail, size=size)
            if self._notifier and (status == 'failed' or (sent and not cancelled)):
                self._notifier.notify(status, 'Images sent to the cloud' if status == 'completed' else
                                      'Some images were not sent to the cloud' if sent else
                                      'Images were not sent to the cloud', detail)
        except Exception as exc:  # reporting must never stop the worker
            log_failure(_log, 'Reporting an image batch failed', exc, traceback=False)
