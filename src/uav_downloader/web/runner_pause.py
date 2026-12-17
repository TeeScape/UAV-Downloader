"""Pause / resume for the single-worker background runners.

Paused means: the task that is running finishes normally, but the worker does not take
the next queued item, and new work is queued instead of started. Resume starts the first
queued item if the runner is idle. A runner using this mixin provides `_lock`, `_state`,
`_queue` and `_start_locked(item)` (start one item; called with `_lock` held; it sets
`_worker_thread`, and the worker sets it to None under the lock when it stops taking work).
The flag itself lives in memory; TaskBoard saves which lanes are paused and re-applies them
at startup.
"""
from __future__ import annotations


class PausableRunner:
    _paused = False
    _worker_thread = None

    def _worker_busy_locked(self) -> bool:
        """True while a worker thread owns this lane. The worker clears the field under the lock
        when it decides to exit, so a finishing worker and a new start never overlap; a crashed
        worker is no longer alive, so the lane does not stay stuck."""
        t = self._worker_thread
        return t is not None and t.is_alive()

    def is_paused(self) -> bool:
        return bool(self._paused)

    def _persist_if_any_locked(self) -> None:
        fn = getattr(self, '_persist_locked', None)
        if callable(fn):
            fn()

    def pause(self) -> None:
        with self._lock:
            self._paused = True

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            if not self._worker_busy_locked() and self._queue:
                item = self._queue.pop(0)
                self._start_locked(item)
                self._persist_if_any_locked()
