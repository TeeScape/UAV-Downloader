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

import json
import threading
import time

from .drive_target import worth_retry
from .errors import get_logger, log_failure

_log = get_logger('runner')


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


class ExportStep:
    """Pipeline step "then send it to the cloud": callable, and savable unlike a closure."""

    def __init__(self, runner, dest: str, folder: str = '', delete_after: bool = False, rel_path: str = ''):
        self._runner, self._rel_path = runner, rel_path
        self.spec = {'dest': dest, 'folder': folder, 'delete_after': bool(delete_after)}

    def __call__(self, rel_path: str = '') -> None:
        self._runner.enqueue(
            rel_path or self._rel_path, self.spec['dest'], remote_folder=self.spec['folder'],
            include_subtitles=True, delete_after_export=self.spec['delete_after'],
        )


class MuxStep:
    """Pipeline step "then put the subtitles in the file", which exports the result itself."""

    def __init__(self, runner, mux: str, dest: str = 'none', delete_after: bool = False, folder: str = ''):
        self._runner = runner
        self.spec = {'mux': mux, 'dest': dest, 'delete_after': bool(delete_after), 'folder': folder}

    def __call__(self, rel_path: str) -> None:
        self._runner.enqueue(rel_path, self.spec['mux'], export_dest=self.spec['dest'],
                             export_folder=self.spec['folder'],
                             delete_after_export=self.spec['delete_after'],
                             delete_source_after_export=self.spec['delete_after'])


class ResumableRunner(PausableRunner):
    """Saves the running and queued tasks in a TaskStore and starts them again after a restart.

    A subclass sets `KIND`, implements `_save_item(item)` (a JSON-safe dict, or None for a task
    not worth repeating) and `_restore_item(saved)`, and keeps `_current` through
    `_start_locked` / `_finish_locked` / `_next_locked`.
    """

    KIND = ''
    MAX_CRASHES = 3   # a task running during this many crashes is dropped, not started again
    STOP_GRACE = 1.0  # seconds a failed task waits to learn that the service is stopping

    def _init_resume(self, store) -> None:
        self._task_store = store
        self._current = None
        self._closing = threading.Event()
        self._graceful = False
        self._crashes: dict[str, int] = {}
        self._waiting: list = []  # only a RetryingRunner puts something here

    def _save_item(self, item):
        raise NotImplementedError

    def _restore_item(self, saved: dict) -> None:
        raise NotImplementedError

    @staticmethod
    def _job_key(job: dict) -> str:
        # Without the parts that change while a job runs.
        return json.dumps({k: v for k, v in job.items() if k not in ('partial', 'export', 'tries', 'retry_at', 'sent', 'error')}, sort_keys=True, ensure_ascii=False)

    def _persist_locked(self) -> None:
        if self._task_store is None or self._closing.is_set():
            return
        jobs = []
        for item in ([self._current] if self._current is not None else []) + self._queue + self._waiting:
            job = self._save_item(item)
            if job is None:
                continue
            crashes = self._crashes.get(self._job_key(job), 0)
            if crashes:
                job['crashes'] = crashes
            if item is self._current and not self._graceful:
                job['running'] = True
            jobs.append(job)
        self._task_store.set_jobs(self.KIND, jobs)

    def _report_crash(self, label: str, rel_path: str, preset: str, error: str) -> None:
        """An unexpected error ended this task: say so before the next one replaces its status."""
        if self._notifier:
            self._notifier.notify('failed', f'{label} ({preset}) failed', f'{rel_path}: {error}')
        if self._history:
            self._history.record(self.KIND, 'failed', rel_path, detail=error)

    def _finish_locked(self) -> bool:
        """The current task ended; True when the worker should take the next one."""
        if self._crashes and self._current is not None:
            job = self._save_item(self._current)
            if job is not None:
                self._crashes.pop(self._job_key(job), None)
        self._current = None
        return bool(self._queue) and not self._paused and not self._closing.is_set()

    def _next_locked(self):
        self._current = self._queue.pop(0)
        self._cancelled.clear()  # a cancel of the previous item must not leak
        return self._current

    def restore(self) -> None:
        """Start again what a restart interrupted. Call once, after pause flags are applied."""
        for saved in self._task_store.pop_all(self.KIND) if self._task_store is not None else []:
            name = str(saved.get('path') or saved.get('name') or '')
            try:
                crashes = int(saved.pop('crashes', 0)) + bool(saved.pop('running', False))
                if crashes >= self.MAX_CRASHES:
                    _log.error('%s task dropped: the service crashed %d times during it', self.KIND, crashes)
                    if self._history:
                        self._history.record(self.KIND, 'failed', name,
                                             detail=f'Not started again: the service crashed {crashes} times during it')
                    continue
                if crashes:
                    self._crashes[self._job_key(saved)] = crashes
                self._restore_item(saved)
            except Exception as exc:  # e.g. the file is gone: the others must still resume
                log_failure(_log, f'Resuming a saved {self.KIND} task failed', exc, traceback=False)

    def close(self) -> None:
        """The service is stopping: keep the saved list as it is now for `restore()`."""
        with self._lock:
            self._graceful = True
            self._persist_locked()
            self._closing.set()

    def _stopping(self) -> bool:
        """For a failed task: was it only the service stopping? systemd kills child processes too."""
        return not self._cancelled.is_set() and self._closing.wait(self.STOP_GRACE)


class RetryingRunner(ResumableRunner):
    """A failed transfer waits in `_waiting` and is tried again after each of RETRY_DELAYS.

    Only the last failure is reported. Items are dicts; `tries`, `retry_at` and `error` are added
    to one that failed and are saved with it. Set `_retry_timer` up by calling `_init_resume`.
    """

    RETRY_DELAYS: tuple[float, ...] = (300.0, 1800.0, 7200.0)
    _retry_timer = None

    def _arm_locked(self) -> None:
        """Wake up when the next waiting task is due."""
        if self._retry_timer is not None:
            self._retry_timer.cancel()
            self._retry_timer = None
        if self._waiting and not self._closing.is_set():
            wait = max(0.0, min(i['retry_at'] for i in self._waiting) - time.time())
            self._retry_timer = threading.Timer(wait, self._retry_due)
            self._retry_timer.daemon = True
            self._retry_timer.start()

    def _retry_due(self) -> None:
        with self._lock:
            if self._closing.is_set():
                return
            now = time.time()
            due = [i for i in self._waiting if i['retry_at'] <= now]
            self._waiting = [i for i in self._waiting if i['retry_at'] > now]
            for item in due:
                item['retry_at'] = 0.0
                if self._state.get('status') == 'running' or self._paused or self._worker_busy_locked():
                    self._queue.append(item)
                else:
                    self._start_locked(item)
            self._persist_locked()
            self._arm_locked()

    def retry_now(self, items: list) -> None:
        with self._lock:
            for item in items:
                item['retry_at'] = 0.0
        self._retry_due()

    def _still_waiting_locked(self, item: dict) -> bool:
        """A task restored before its next try is due goes back to waiting."""
        if item.get('retry_at', 0) <= time.time():
            return False
        self._waiting.append(item)
        self._arm_locked()
        self._persist_locked()
        return True

    def _wait_for_retry(self, item: dict, exc: Exception, reason: str, *, image: bool = False) -> bool:
        """Put a failed task aside to be tried again; False when it is over."""
        tries = item.get('tries', 0)
        if tries >= len(self.RETRY_DELAYS) or not worth_retry(exc):
            return False
        with self._lock:
            now = time.time()
            at = now + self.RETRY_DELAYS[tries]
            if image:  # a set of pictures comes back together, so that it is reported together
                at = next((i['retry_at'] for i in self._waiting
                           if i.get('image') and i['tries'] == tries + 1 and i['retry_at'] > now), at)
            item.update(tries=tries + 1, retry_at=at, error=reason, image=image)
            self._waiting.append(item)
            self._state.update({
                'status': 'failed', 'finished_at': int(now),
                'error': f'{reason} — trying again in {max(1, round((at - now) / 60))} min',
            })
            self._arm_locked()
        return True
