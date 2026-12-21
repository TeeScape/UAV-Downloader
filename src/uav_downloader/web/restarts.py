"""Notice when the service keeps restarting (crash loop) so it can alert once."""
from __future__ import annotations

import json
import os
from pathlib import Path
import time

RESTART_WINDOW_SECONDS = 600
RESTART_ALERT_COUNT = 4  # deploys restart once or twice; four in ten minutes is a loop
MAX_KEPT = 20


def record_start(state_dir, *, now: float | None = None) -> tuple[int, bool]:
    """Log this start in ``starts.json``; return (starts within the window, alert now?).

    The alert fires once per loop: not again until the window has passed since the
    last alert. Storage problems never stop the server from starting.
    """
    path = Path(state_dir) / 'starts.json'
    now = time.time() if now is None else float(now)
    starts: list[float] = []
    alerted_at = 0.0
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(raw, dict):
            starts = [float(t) for t in raw.get('starts', []) if isinstance(t, (int, float))]
            value = raw.get('alerted_at', 0)
            alerted_at = float(value) if isinstance(value, (int, float)) else 0.0
    except (OSError, ValueError, TypeError):
        pass
    recent = [t for t in starts if now - RESTART_WINDOW_SECONDS <= t <= now] + [now]
    alert = len(recent) >= RESTART_ALERT_COUNT and now - alerted_at > RESTART_WINDOW_SECONDS
    if alert:
        alerted_at = now
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_text(json.dumps({'starts': recent[-MAX_KEPT:], 'alerted_at': alerted_at}),
                       encoding='utf-8')
        os.replace(tmp, path)
    except OSError:
        pass
    return len(recent), alert
