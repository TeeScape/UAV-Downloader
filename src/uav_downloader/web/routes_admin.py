"""POST routes for Tasks, Watch lists, Retention, state backup, health check, Rapidgator and
the subtitle glossary, split out of server.py.

Each handler takes (req, data, ctx) like routes_files; errors are raised and mapped to HTTP
statuses by server.py's do_POST.
"""
from dataclasses import dataclass

from . import rapidgator as rapidgator_mod


@dataclass(frozen=True)
class AdminContext:
    task_board: object
    watch_mgr: object
    subtitle_runner: object
    retention: object
    state_bk: object
    health: object
    rg_store: object
    glossary_store: object


_TASK_ACTIONS = ('remove', 'retry', 'move', 'clear', 'stop', 'pause', 'resume')


def _tasks_action(req, data, ctx):
    if set(data) - {'kind', 'action', 'id', 'where'}:
        raise ValueError('Expected kind, action, id, where')
    kind, act = str(data.get('kind') or ''), str(data.get('action') or '')
    if act not in _TASK_ACTIONS:
        raise ValueError('Unknown task action')
    board = ctx.task_board
    if act in ('remove', 'retry'):
        result = getattr(board, act)(kind, str(data.get('id') or ''))
    elif act == 'move':
        result = board.move(kind, str(data.get('id') or ''), str(data.get('where') or ''))
    else:
        result = getattr(board, act)(kind)
    req._send(200, result)


def _glossary(req, data, ctx):
    if 'entries' not in data or set(data) - {'entries', 'text'}:
        raise ValueError('Expected entries')
    req._send(200, ctx.glossary_store.replace(data['entries'], data.get('text')))


def _retention(req, data, ctx):
    req._send(200, ctx.retention.update(data))


def _retention_run(req, data, ctx):
    mode = data.get('mode')
    if mode not in ('preview', 'delete') or set(data) - {'mode', 'days'}:
        raise ValueError('Expected {mode: preview|delete, days?}')
    req._send(200 if mode == 'preview' else 202,
              ctx.retention.run_now(delete=mode == 'delete', days=data.get('days')))


def _empty(data):
    if data:
        raise ValueError('Expected an empty object')


def _backup_run(req, data, ctx):
    _empty(data)
    req._send(202, ctx.state_bk.run_now())


def _health_run(req, data, ctx):
    _empty(data)
    req._send(202, ctx.health.run_now())


def _rapidgator(req, data, ctx):
    try:
        req._send(200, ctx.rg_store.update(data))
    except rapidgator_mod.RapidgatorError as exc:
        req._send(200, {**ctx.rg_store.status(), 'error': str(exc)})


def _watch_add(req, data, ctx):
    if data.get('subtitle_mode') == 'th':
        ctx.subtitle_runner.require_llm_translator()
    req._send(200, ctx.watch_mgr.add(data))


def _watch_id(data):
    if set(data) != {'id'} or not isinstance(data['id'], str):
        raise ValueError('Expected only id')
    return data['id']


def _watch_remove(req, data, ctx):
    req._send(200, ctx.watch_mgr.remove(_watch_id(data)))


def _watch_check(req, data, ctx):
    req._send(200, ctx.watch_mgr.check_now(_watch_id(data)))


def _watch_update(req, data, ctx):
    if set(data) != {'id', 'settings'} or not isinstance(data['id'], str):
        raise ValueError('Expected id and settings')
    settings = data['settings']
    if isinstance(settings, dict) and settings.get('subtitle_mode') == 'th':
        # The edit form always sends the mode: only a change to Thai is refused.
        if any(w['id'] == data['id'] and w['subtitle_mode'] != 'th'
               for w in ctx.watch_mgr.list()['watches']):
            ctx.subtitle_runner.require_llm_translator()
    req._send(200, ctx.watch_mgr.update(data['id'], settings))


def _watch_toggle(req, data, ctx):
    if set(data) != {'id', 'enabled'} or not isinstance(data['id'], str):
        raise ValueError('Expected id and enabled')
    req._send(200, ctx.watch_mgr.set_enabled(data['id'], data['enabled']))


POST_ROUTES = {
    '/api/tasks/action': _tasks_action,
    '/api/subtitle/glossary': _glossary,
    '/api/retention': _retention,
    '/api/retention/run': _retention_run,
    '/api/backup/state/run': _backup_run,
    '/api/health/subtitles/run': _health_run,
    '/api/rapidgator': _rapidgator,
    '/api/watch/add': _watch_add,
    '/api/watch/remove': _watch_remove,
    '/api/watch/check': _watch_check,
    '/api/watch/update': _watch_update,
    '/api/watch/toggle': _watch_toggle,
}
