"""POST routes for the download queue, notifications, admin credentials and runtime settings,
history and temp cleanup, split out of server.py.

Each handler takes (req, data, ctx) like routes_files; errors are raised and mapped to HTTP
statuses by server.py's do_POST.
"""
from dataclasses import dataclass

from . import metrics as metrics_mod


@dataclass(frozen=True)
class CoreContext:
    queue: object
    notifier: object
    auth_store: object
    admin_runtime: object
    history_log: object
    runners: tuple  # subtitle, enhance, convert, export, pikpak: checked before temp cleanup
    subtitle_runner: object


def _queue_add(req, data, ctx):
    allow_cloud = data.get('allow_cloud', False)
    if not {'jobs'} <= set(data) <= {'jobs', 'allow_cloud'} or not isinstance(allow_cloud, bool):
        raise ValueError('Expected only jobs and allow_cloud')
    jobs = data['jobs']
    if isinstance(jobs, list) and any(isinstance(j, dict) and j.get('subtitle_mode') == 'th' for j in jobs):
        ctx.subtitle_runner.require_llm_translator()  # refuse before hours of downloading
    added, duplicates = ctx.queue.add_checked(jobs, allow_cloud=allow_cloud)
    req._send(201 if added else 200, {'jobs': added, 'duplicates': duplicates})


def _queue_bulk(action):
    def handler(req, data, ctx):
        if data:
            raise ValueError('Expected an empty object')
        getattr(ctx.queue, action)()
        req._send(200, ctx.queue.snapshot())
    return handler


def _queue_job(action):
    def handler(req, data, ctx):
        if set(data) != {'id'} or not isinstance(data['id'], str):
            raise ValueError('Expected only id')
        getattr(ctx.queue, action)(data['id'])
        req._send(200, ctx.queue.snapshot())
    return handler


def _notify_config(req, data, ctx):
    req._send(200, ctx.notifier.update(data))


def _notify_test(req, data, ctx):
    if data:
        raise ValueError('Expected an empty object')
    req._send(200, {'sent': ctx.notifier.send_test()})


def _admin_credentials(req, data, ctx):
    allowed_cred = {'current_password', 'new_username', 'new_password'}
    if not set(data) <= allowed_cred or 'current_password' not in data:
        raise ValueError('Expected current_password and new_username/new_password')
    res = ctx.auth_store.update_credentials(
        current_password=data.get('current_password', ''),
        new_username=data.get('new_username'),
        new_password=data.get('new_password'),
    )
    ctx.history_log.record('admin', 'completed', res['username'], detail='Updated admin Basic Auth credentials')
    req._send(200, res)


def _admin_runtime(req, data, ctx):
    updated = ctx.admin_runtime.update(data)
    ctx.history_log.record('admin', 'completed', 'runtime settings', detail='Updated admin runtime settings')
    req._send(200, {'settings': updated})


def _history_clear(req, data, ctx):
    if data:
        raise ValueError('Expected an empty object')
    removed = ctx.history_log.clear()
    req._send(200, {'cleared': removed, 'entries': [], 'total': 0})


def _system_cleanup(req, data, ctx):
    if not set(data) <= {'dry_run'}:
        raise ValueError('Expected optional dry_run')
    dry_run = bool(data.get('dry_run', False))
    if not dry_run:
        q_snap = ctx.queue.snapshot()
        has_active_dl = any(
            j.get('status') in {'pending', 'running', 'cancelling'}
            for j in (q_snap.get('jobs') or [])
        )
        has_active_runner = any(r.snapshot().get('status') == 'running' for r in ctx.runners)
        if has_active_dl or has_active_runner:
            raise ValueError('Cannot clean temp files while a job is running')
    res = metrics_mod.cleanup_temp_artifacts(ctx.queue.root, dry_run=dry_run)
    if not dry_run and res.get('removed_count', 0) > 0:
        ctx.history_log.record(
            'cleanup', 'completed', f"{res['removed_count']} temp items",
            detail=f"freed {round(res['freed_bytes'] / (1024 * 1024), 1)} MB",
            size=int(res['freed_bytes']),
        )
    req._send(200, res)


POST_ROUTES = {
    '/api/queue': _queue_add,
    '/api/resume': _queue_bulk('resume'),
    '/api/clear': _queue_bulk('clear'),
    '/api/clear-failed': _queue_bulk('clear_failed'),
    '/api/cancel': _queue_job('cancel'),
    '/api/retry': _queue_job('retry'),
    '/api/remove': _queue_job('remove'),
    '/api/start-now': _queue_job('start_now'),
    '/api/notify/config': _notify_config,
    '/api/notify/test': _notify_test,
    '/api/admin/credentials': _admin_credentials,
    '/api/admin/runtime': _admin_runtime,
    '/api/history/clear': _history_clear,
    '/api/system/cleanup': _system_cleanup,
}
