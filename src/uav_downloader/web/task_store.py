"""Persistent background task queue store for auto-resume across restarts."""
from __future__ import annotations

import json
from pathlib import Path
import threading
from typing import Any


class TaskStore:
    """Thread-safe JSON store at `<state_dir>/tasks.json` for pending/running jobs."""

    def __init__(self, state_dir: Path):
        self.path = Path(state_dir) / 'tasks.json'
        self._lock = threading.RLock()
        self._data: dict[str, list[dict[str, Any]]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                with self._lock:
                    for k, v in raw.items():
                        if isinstance(k, str) and isinstance(v, list):
                            self._data[k] = [item for item in v if isinstance(item, dict)]
        except Exception:
            pass

    def _save_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(self.path)

    def set_jobs(self, kind: str, jobs: list[dict[str, Any]]) -> None:
        with self._lock:
            if jobs:
                self._data[kind] = list(jobs)
            else:
                self._data.pop(kind, None)
            try:
                self._save_locked()
            except OSError:
                pass

    def pop_all(self, kind: str) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._data.pop(kind, []))
            try:
                self._save_locked()
            except OSError:
                pass
            return items

    def snapshot(self) -> dict[str, list[dict[str, Any]]]:
        with self._lock:
            return {k: list(v) for k, v in self._data.items()}
