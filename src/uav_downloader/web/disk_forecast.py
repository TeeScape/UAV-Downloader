"""Background disk watcher: low-space alerts without an open browser, plus a fill-rate forecast.

Samples used bytes every 30 min into state/disk_history.json (7 days kept). A least-squares
slope over the last 24 h, or over the last 3 h when that is lower (the filling has slowed or
space is being freed), gives GB/day; when free space would run out within
UAV_DISK_FORECAST_HOURS (default 24) a webhook alert fires (6 h cooldown, kept across restarts).
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Callable

from .metrics import disk_advice

SAMPLE_SECONDS = 30 * 60
FIRST_SAMPLE_DELAY = 120
KEEP_SECONDS = 7 * 24 * 3600
WINDOW_SECONDS = 24 * 3600
RECENT_SECONDS = 3 * 3600
MIN_SPAN_SECONDS = 6 * 3600
ALERT_COOLDOWN_SECONDS = 6 * 3600
HISTORY_NAME = 'Disk forecast'


def forecast_hours() -> float:
    try:
        return max(1.0, float(os.environ.get('UAV_DISK_FORECAST_HOURS', '24') or 24))
    except ValueError:
        return 24.0


def growth_per_second(samples: list[list[float]], now: float) -> float | None:
    """How fast the disk fills now: the day's slope, or the last hours' when that is lower.

    The day alone keeps announcing a full disk long after the filling stopped or the
    space was freed. None if there is too little data.
    """
    pts = [(t, u) for t, u in samples if now - t <= WINDOW_SECONDS]
    if len(pts) < 3 or pts[-1][0] - pts[0][0] < MIN_SPAN_SECONDS:
        return None
    day = _slope(pts)
    recent = _slope([(t, u) for t, u in pts if now - t <= RECENT_SECONDS])
    return day if day is None or recent is None else min(day, recent)


def _slope(pts: list[tuple[float, float]]) -> float | None:
    """Least-squares slope of used bytes; None with fewer than 3 samples."""
    if len(pts) < 3:
        return None
    n = len(pts)
    mt = sum(t for t, _ in pts) / n
    mu = sum(u for _, u in pts) / n
    den = sum((t - mt) ** 2 for t, _ in pts)
    if den <= 0:
        return None
    return sum((t - mt) * (u - mu) for t, u in pts) / den


class DiskForecast:
    def __init__(self, state_dir: Path, download_root: Path, *, notifier=None, history=None,
                 usage: Callable[[Path], object] = shutil.disk_usage,
                 clock: Callable[[], float] = time.time,
                 threshold_alert: Callable[[], None] | None = None,
                 autostart: bool = True):
        self.path = Path(state_dir) / 'disk_history.json'
        self.root = Path(download_root)
        self._notifier = notifier
        self._history = history
        self._usage = usage
        self._clock = clock
        self._threshold_alert = threshold_alert
        self._lock = threading.Lock()
        self._samples: list[list[float]] = []
        self._last_alert = 0.0
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(data, list):
                self._samples = [[float(t), float(u)] for t, u in data
                                 if isinstance(t, (int, float)) and isinstance(u, (int, float))]
        except (OSError, ValueError, TypeError):
            pass
        if history is not None:
            # A restart must not repeat an alert that was just sent.
            self._last_alert = max((float(e.get('ts') or 0) for e in history.list(limit=100000)
                                    if e.get('name') == HISTORY_NAME), default=0.0)
        if autostart:
            threading.Thread(target=self._loop, daemon=True, name='uav-disk-forecast').start()

    def _save_locked(self) -> None:
        try:
            tmp = self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps(self._samples), encoding='utf-8')
            os.replace(tmp, self.path)
        except OSError:
            pass

    def sample(self) -> dict:
        disk = self._usage(self.root.resolve())
        now = self._clock()
        with self._lock:
            self._samples.append([now, float(disk.used)])
            self._samples = [s for s in self._samples if now - s[0] <= KEEP_SECONDS]
            self._save_locked()
        result = self.estimate(free=disk.free)
        self._maybe_alert(result, now)
        return result

    def estimate(self, *, free: float | None = None) -> dict:
        now = self._clock()
        if free is None:
            try:
                free = float(self._usage(self.root.resolve()).free)
            except OSError:
                return {'growth_bytes_per_day': None, 'full_in_hours': None}
        with self._lock:
            slope = growth_per_second(self._samples, now)
        if slope is None:
            return {'growth_bytes_per_day': None, 'full_in_hours': None}
        hours = round(free / slope / 3600, 1) if slope > 0 else None
        return {'growth_bytes_per_day': round(slope * 86400), 'full_in_hours': hours}

    def _maybe_alert(self, result: dict, now: float) -> None:
        hours = result.get('full_in_hours')
        if hours is None or hours > forecast_hours():
            return
        if self._last_alert and now - self._last_alert < ALERT_COOLDOWN_SECONDS:
            return
        self._last_alert = now
        gb_day = (result.get('growth_bytes_per_day') or 0) / 1e9
        msg = f'At the current rate (+{gb_day:.1f} GB/day) the disk will be full in about {hours:.0f} h. {disk_advice(self.root)}'
        if self._notifier is not None:
            self._notifier.notify('disk_warning', 'Disk filling up fast', msg)
        if self._history is not None:
            self._history.record('disk', 'failed', HISTORY_NAME, detail=msg)

    def _loop(self) -> None:
        time.sleep(FIRST_SAMPLE_DELAY)
        while True:
            try:
                self.sample()
                if self._threshold_alert is not None:
                    self._threshold_alert()
            except Exception:
                pass
            time.sleep(SAMPLE_SECONDS)
