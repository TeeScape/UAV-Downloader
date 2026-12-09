"""Persistent bounded JSONL activity/download history log."""
from __future__ import annotations

import json
from pathlib import Path
import threading
import time
from typing import Any

MAX_HISTORY_ENTRIES = 1000


class HistoryLog:
    """Thread-safe bounded activity log persisted to `<state_dir>/history.jsonl`."""

    def __init__(self, state_dir: Path, max_entries: int = MAX_HISTORY_ENTRIES):
        self.path = Path(state_dir) / 'history.jsonl'
        self.max_entries = max(50, int(max_entries))
        self._lock = threading.RLock()
        self._entries: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        loaded: list[dict[str, Any]] = []
        try:
            for line in self.path.read_text(encoding='utf-8', errors='replace').splitlines():
                text = line.strip()
                if not text:
                    continue
                try:
                    obj = json.loads(text)
                    if isinstance(obj, dict) and 'name' in obj:
                        loaded.append(obj)
                except ValueError:
                    continue
        except OSError:
            return
        with self._lock:
            self._entries = loaded[-self.max_entries:]

    def _rewrite_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        payload = ''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in self._entries)
        tmp.write_text(payload, encoding='utf-8')
        tmp.replace(self.path)

    def record(
        self,
        kind: str,
        status: str,
        name: str,
        *,
        detail: str = '',
        size: int = 0,
    ) -> dict[str, Any]:
        entry = {
            'ts': int(time.time()),
            'kind': str(kind or 'event').strip().lower(),
            'status': str(status or 'completed').strip().lower(),
            'name': str(name or '').strip()[:500],
            'detail': str(detail or '').strip()[:300],
            'size': max(0, int(size or 0)),
        }
        with self._lock:
            self._entries.append(entry)
            if len(self._entries) > self.max_entries:
                self._entries = self._entries[-self.max_entries:]
                try:
                    self._rewrite_locked()
                except OSError:
                    pass
            else:
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    with open(self.path, 'a', encoding='utf-8') as fh:
                        fh.write(json.dumps(entry, ensure_ascii=False) + '\n')
                except OSError:
                    pass
        return entry

    def list(self, *, limit: int = 300) -> list[dict[str, Any]]:
        with self._lock:
            items = list(reversed(self._entries))
        return items[:max(1, int(limit))]

    def count(self) -> int:
        with self._lock:
            return len(self._entries)

    def clear(self) -> int:
        with self._lock:
            removed = len(self._entries)
            self._entries.clear()
            try:
                if self.path.exists():
                    self.path.unlink()
            except OSError:
                pass
            return removed
