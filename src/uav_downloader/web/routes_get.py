"""Authenticated JSON GET routes (status snapshots), split out of server.py.

Each handler takes the GetContext and returns the JSON payload; server.py's do_GET checks auth
and sends it with 200. Ticket-based binary routes (cover, frame, stream) stay in server.py.
"""
import time
from dataclasses import dataclass

from . import converter as converter_mod
from . import metrics as metrics_mod
from . import pikpak as pikpak_mod


@dataclass(frozen=True)
class GetContext:
    queue: object
    library_payload: object
    rg_store: object
    task_board: object
    glossary_store: object
    retention: object
    state_bk: object
    health: object
    watch_mgr: object
    subtitle_runner: object
    pikpak_runner: object
    convert_runner: object
    enhance_runner: object
    export_runner: object
    disk_fc: object
    notifier: object
    auth_store: object
    admin_runtime: object
    history_log: object
    started_at: float


def _pikpak_status(ctx):
    return {
        'available': pikpak_mod.available(),
        'task': ctx.pikpak_runner.snapshot(),
        'convert_task': ctx.convert_runner.snapshot(),
        'export_task': ctx.export_runner.snapshot(),
        'cloud': converter_mod.cloud_capabilities(),
    }


def _active_tasks(ctx):
    active = []
    sub = ctx.subtitle_runner.snapshot()
    if sub.get('status') == 'running':
        cues = f"{sub['cues_done']}/{sub['cues_total']} lines" if sub.get('cues_total') else ''
        eta = f"ETA ~{sub['eta']}" if sub.get('eta') else ''
        extra = ' · '.join(x for x in (sub.get('stage') or '', cues, eta) if x)
        active.append({
            'kind': 'subtitle',
            'label': f"AI Subtitle ({sub.get('mode', '')}): {sub.get('path', '')}",
            'detail': extra,
            'percent': int(sub.get('percent') or 0),
            'queued': int(sub.get('queued') or 0),
            'preview': list(sub.get('preview') or [])[-2:],
        })
    for kind, snap, prefix in (
        ('pikpak', ctx.pikpak_runner.snapshot(), 'PikPak Pull'),
        ('convert', ctx.convert_runner.snapshot(), 'Convert'),
        ('enhance', ctx.enhance_runner.snapshot(), 'AI Enhance'),
        ('export', ctx.export_runner.snapshot(), 'Cloud Export'),
    ):
        if snap.get('status') == 'running':
            name = snap.get('path') or snap.get('name') or ''
            st_txt = str(snap.get('stage') or '')
            eta_txt = f"ETA ~{snap['eta']}" if snap.get('eta') else ''
            active.append({
                'kind': kind,
                'label': f"{prefix}: {name}",
                'detail': ' · '.join(x for x in (st_txt, eta_txt) if x),
                'percent': int(snap.get('percent') or 0),
                'queued': int(snap.get('queued') or 0),
                'preview': [],
            })
    return active


def _system(ctx):
    sys_data = metrics_mod.system_metrics(ctx.queue.root)
    sys_data['active_tasks'] = _active_tasks(ctx)
    fc = ctx.disk_fc.estimate(free=sys_data.get('disk_free') or None)
    sys_data['disk_growth_per_day'] = fc['growth_bytes_per_day']
    sys_data['disk_full_in_hours'] = fc['full_in_hours']
    metrics_mod.check_disk_alert(sys_data, ctx.notifier, ctx.queue.root)
    return sys_data


def _admin_info(ctx):
    return {
        **ctx.auth_store.status(),
        'uptime_seconds': int(time.monotonic() - ctx.started_at),
        'settings': ctx.admin_runtime.snapshot(),
    }


def _history(ctx):
    return {'entries': ctx.history_log.list(limit=300), 'total': ctx.history_log.count()}


GET_ROUTES = {
    '/api/queue': lambda ctx: ctx.queue.snapshot(),
    '/api/library': lambda ctx: ctx.library_payload(),
    '/api/rapidgator': lambda ctx: ctx.rg_store.status(),
    '/api/tasks': lambda ctx: ctx.task_board.snapshot(),
    '/api/subtitle/glossary': lambda ctx: ctx.glossary_store.status(),
    '/api/retention': lambda ctx: ctx.retention.status(),
    '/api/backup/state': lambda ctx: ctx.state_bk.status(),
    '/api/health/subtitles': lambda ctx: ctx.health.status(),
    '/api/watch': lambda ctx: ctx.watch_mgr.list(),
    '/api/pikpak/status': _pikpak_status,
    '/api/system': _system,
    '/api/notify/config': lambda ctx: ctx.notifier.get_public_config(),
    '/api/admin/info': _admin_info,
    '/api/history': _history,
}
