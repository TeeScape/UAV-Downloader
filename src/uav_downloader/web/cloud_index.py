"""Which videos are already on Google Drive, so the queue does not download them twice.

The video names under the export folder are listed with rclone every few hours into
state/cloud_index.json; a finished export is added at once. Lookups read memory only, so
adding to the queue never waits for the network. A failed listing keeps the last good one.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from .errors import get_logger, log_failure
from .library import VIDEO_EXTENSIONS
from .queue import extract_video_code

REFRESH_SECONDS = 6 * 3600
RETRY_SECONDS = 30 * 60
FIRST_DELAY = 30
LIST_TIMEOUT = 300

# Short outputs this app names itself: owning a clip is not owning the film.
_CLIP_RE = re.compile(r'\.(trim|preview\d+s|clip\d+s-\d+s)(?=[._])', re.IGNORECASE)

_log = get_logger('cloud_index')


def video_key(text: str) -> tuple[str, bool] | None:
    """``(code, uncensored)``: the uncensored release is another video, not a duplicate.

    Only ``CODE-uncensored…`` counts; the word is also common inside titles.
    """
    code = extract_video_code(text)
    return (code, f'{code}-uncensored' in str(text).lower()) if code else None


class CloudIndex:
    def __init__(self, state_dir: Path, *, run=subprocess.run,
                 clock: Callable[[], float] = time.time, autostart: bool = True):
        self.path = Path(state_dir) / 'cloud_index.json'
        self._run = run
        self._clock = clock
        self._lock = threading.Lock()
        self._at = 0.0
        self._names: list[str] = []
        self._new: list[str] = []  # exported while a listing may be running
        self._keys: dict[tuple[str, bool], str] = {}
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            self._at = float(data['at'])
            self._names = [n for n in data['names'] if isinstance(n, str)]
        except (OSError, ValueError, TypeError, KeyError):
            pass
        self._index_locked()
        if autostart:
            threading.Thread(target=self._loop, daemon=True, name='uav-cloud-index').start()

    def _index_locked(self) -> None:
        self._keys = {}
        for name in self._names:
            base = name.rsplit('/', 1)[-1]
            key = None if _CLIP_RE.search(base) else video_key(base)
            if key:
                self._keys.setdefault(key, name)

    def _save_locked(self) -> None:
        try:
            tmp = self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps({'at': self._at, 'names': self._names}, ensure_ascii=False), encoding='utf-8')
            os.replace(tmp, self.path)
        except OSError as exc:
            log_failure(_log, 'Saving the Drive index failed', exc, traceback=False)

    def find(self, url: str) -> str:
        """Drive path of the video this URL would download again, or ''."""
        key = video_key(url)
        with self._lock:
            return self._keys.get(key, '') if key else ''

    def add(self, name: str) -> None:
        if Path(name).suffix.lower() not in VIDEO_EXTENSIONS:
            return
        with self._lock:
            self._new.append(name)
            if name not in self._names:
                self._names.append(name)
                self._index_locked()
                self._save_locked()

    def refresh(self) -> bool:
        from . import converter
        if not converter.gdrive_available():
            return False
        folder = converter.default_cloud_folder('gdrive')
        with self._lock:
            self._new = []
        try:
            proc = self._run(
                [converter.rclone_bin(), 'lsf', '-R', '--files-only', '--fast-list',
                 f'{converter.gdrive_remote()}:{folder}'],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                timeout=LIST_TIMEOUT,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            log_failure(_log, 'Listing Drive failed', exc, traceback=False)
            return False
        if proc.returncode != 0:
            _log.warning('Listing Drive failed: rclone exit %s', proc.returncode)
            return False
        names = [f'{folder}/{line}' for line in proc.stdout.decode('utf-8', 'replace').splitlines()
                 if Path(line).suffix.lower() in VIDEO_EXTENSIONS]
        with self._lock:
            self._names = list(dict.fromkeys(names + self._new))
            self._at = self._clock()
            self._index_locked()
            self._save_locked()
        return True

    def _loop(self) -> None:
        time.sleep(max(FIRST_DELAY, min(REFRESH_SECONDS, self._at + REFRESH_SECONDS - self._clock())))
        while True:
            try:
                ok = self.refresh()
            except Exception as exc:  # the loop must survive anything
                log_failure(_log, 'Refreshing the Drive index failed', exc)
                ok = False
            time.sleep(REFRESH_SECONDS if ok else RETRY_SECONDS)
