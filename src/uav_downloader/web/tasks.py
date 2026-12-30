"""One view over every background runner's queue (subtitle, convert, enhance, export, PikPak).

Each runner is single-worker with `_lock`, `_state` and a `_queue` list it pops from the
front. Queued items have no ids of their own, so they are addressed by `id(item)` (hex):
stable while the item sits in the list and never reused for another live item, which makes
remove/move safe even if the worker pops between a list call and an action.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

KINDS = ('subtitle', 'convert', 'enhance', 'export', 'pikpak')
LABELS = {'subtitle': 'AI Subtitle', 'convert': 'Convert', 'enhance': 'AI Enhance',
          'export': 'Cloud Export', 'pikpak': 'PikPak Pull'}


def describe(kind: str, item: Any) -> dict[str, str]:
    if isinstance(item, tuple):          # subtitle: (path, rel, mode, asr, tx) · enhance: (path, rel, preset, preview, opts, cb)
        rel = str(item[1]) if len(item) > 1 else ''
        what = str(item[2]) if len(item) > 2 else ''
        if kind == 'enhance' and len(item) > 3 and item[3]:
            what += ' · preview'
        return {'name': rel, 'detail': what}
    if isinstance(item, dict):
        if kind == 'pikpak':
            steps = [s for s in (item.get('convert_preset'), item.get('enhance_preset')) if s and s != 'none']
            if item.get('subtitle_mode') not in (None, 'none'):
                steps.append('sub ' + str(item['subtitle_mode']))
            if item.get('export_dest') not in (None, 'none'):
                steps.append('→ ' + str(item['export_dest']))
            return {'name': str(item.get('name') or item.get('id') or ''), 'detail': ' · '.join(steps)}
        if kind == 'export':
            return {'name': str(item.get('rel_path') or ''), 'detail': '→ ' + str(item.get('dest') or '')}
        return {'name': str(item.get('rel_path') or ''), 'detail': str(item.get('preset') or '')}
    return {'name': str(item), 'detail': ''}


class TaskBoard:
    def __init__(self, runners: dict[str, Any], state_dir: Path | str | None = None):
        self.runners = {k: r for k, r in runners.items() if k in KINDS and r is not None}
        self._pause_lock = threading.Lock()  # one pause/resume + save at a time, so the file matches
        # Paused lanes survive a restart. Build the board before restoring saved queues, so a
        # paused lane holds its restored items instead of starting them.
        self._pause_file = Path(state_dir) / 'tasks_paused.json' if state_dir is not None else None
        for kind in self._load_paused():
            r = self.runners.get(kind)
            if r is not None and callable(getattr(r, 'pause', None)):
                r.pause()

    def _load_paused(self) -> list[str]:
        if self._pause_file is None:
            return []
        try:
            data = json.loads(self._pause_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return []
        return [k for k in data if k in KINDS] if isinstance(data, list) else []

    def _save_paused(self) -> None:
        if self._pause_file is None:
            return
        kinds = [k for k in KINDS if k in self.runners and getattr(self.runners[k], '_paused', False)]
        self._pause_file.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self._pause_file.parent, prefix='.tasks_paused.')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(kinds, f)
            os.replace(tmp, self._pause_file)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def _runner(self, kind: str):
        r = self.runners.get(kind)
        if r is None:
            raise ValueError('Unknown task type')
        return r

    def snapshot(self) -> dict:
        lanes = []
        for kind in KINDS:
            r = self.runners.get(kind)
            if r is None:
                continue
            with r._lock:
                paused = bool(getattr(r, '_paused', False))
                state = dict(r._state)
                queued = [{'id': format(id(it), 'x'), **describe(kind, it)} for it in r._queue]
                waiting = [{'id': format(id(it), 'x'), **describe(kind, it), 'retry_at': int(it['retry_at']),
                            'error': str(it['error'])[:200]} for it in getattr(r, '_waiting', ())]
            running = None
            if state.get('status') == 'running':
                running = {
                    'name': str(state.get('path') or state.get('name') or ''),
                    'detail': str(state.get('preset') or state.get('mode') or state.get('dest') or ''),
                    'stage': str(state.get('stage') or ''),
                    'percent': int(state.get('percent') or 0),
                    'eta': str(state.get('eta') or ''),
                }
            last = None
            if state.get('status') in ('completed', 'failed', 'cancelled'):
                last = {'status': state['status'], 'name': str(state.get('path') or state.get('name') or ''),
                        'error': str(state.get('error') or '')[:200]}
            lanes.append({'kind': kind, 'label': LABELS[kind], 'running': running, 'queued': queued, 'waiting': waiting, 'last': last,
                          'paused': paused, 'can_pause': callable(getattr(r, 'pause', None))})
        return {'lanes': lanes, 'total_running': sum(1 for l in lanes if l['running']),
                'total_queued': sum(len(l['queued']) for l in lanes),
                'total_waiting': sum(len(l['waiting']) for l in lanes)}

    def uses(self, rel_path: str, *, ignore: str = '') -> bool:
        """True when a running or queued task (other than kind `ignore`) works on this file."""
        for lane in self.snapshot()['lanes']:
            if lane['kind'] == ignore:
                continue
            if any(t['name'] == rel_path for t in [lane['running'], *lane['queued'], *lane['waiting']] if t):
                return True
        return False

    def _find(self, r, item_id: str) -> int:
        for i, it in enumerate(r._queue):
            if format(id(it), 'x') == item_id:
                return i
        raise ValueError('Task already started or no longer queued')

    @staticmethod
    def _waiting(r, item_id: str):
        """The failed transfer that waits for its next try, or None."""
        return next((it for it in getattr(r, '_waiting', ()) if format(id(it), 'x') == item_id), None)

    def retry(self, kind: str, item_id: str) -> dict:
        """Try a waiting task now; all of them without an id."""
        r = self._runner(kind)
        with r._lock:
            item = self._waiting(r, item_id)
            if item_id and item is None:
                raise ValueError('Task already started or no longer waiting')
            if getattr(r, '_waiting', None):
                r.retry_now([item] if item_id else list(r._waiting))
        return self.snapshot()

    @staticmethod
    def _persist(r) -> None:
        fn = getattr(r, '_persist_locked', None)
        if callable(fn):
            fn()

    def remove(self, kind: str, item_id: str) -> dict:
        r = self._runner(kind)
        with r._lock:
            again = self._waiting(r, item_id)
            if again is not None:
                r._waiting.remove(again)
            else:
                r._queue.pop(self._find(r, item_id))
            self._persist(r)
        return self.snapshot()

    def move(self, kind: str, item_id: str, where: str) -> dict:
        if where not in ('up', 'down', 'top'):
            raise ValueError('Invalid move')
        r = self._runner(kind)
        with r._lock:
            i = self._find(r, item_id)
            item = r._queue.pop(i)
            j = 0 if where == 'top' else max(0, min(len(r._queue), i + (-1 if where == 'up' else 1)))
            r._queue.insert(j, item)
            self._persist(r)
        return self.snapshot()

    def clear(self, kind: str) -> dict:
        r = self._runner(kind)
        with r._lock:
            r._queue.clear()  # not _waiting: those failed, and nobody was told yet
            self._persist(r)
        return self.snapshot()

    def pause(self, kind: str) -> dict:
        """Let the running task finish, but start nothing new until resumed."""
        r = self._runner(kind)
        if not callable(getattr(r, 'pause', None)):
            raise ValueError('This queue cannot be paused')
        with self._pause_lock:
            r.pause()
            self._save_paused()
        return self.snapshot()

    def resume(self, kind: str) -> dict:
        r = self._runner(kind)
        if not callable(getattr(r, 'resume', None)):
            raise ValueError('This queue cannot be paused')
        with self._pause_lock:
            r.resume()
            self._save_paused()
        return self.snapshot()

    def stop(self, kind: str) -> dict:
        """Cancel the running task and its queue (the runner's own cancel); failed ones still wait."""
        self._runner(kind).cancel()
        return self.snapshot()
