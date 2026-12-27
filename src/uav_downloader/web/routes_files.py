"""POST /api/files/* and /api/pikpak/* routes, split out of server.py.

Each handler takes (req, data, ctx): `req` is the request handler (for _send/_send_file),
`data` the parsed JSON object, `ctx` a RouteContext. Errors are raised and mapped to HTTP
statuses by server.py's do_POST, exactly as before.
"""
from dataclasses import dataclass
from pathlib import Path

from . import converter as converter_mod
from . import filemanager as filemanager_mod
from . import pikpak as pikpak_mod


@dataclass(frozen=True)
class RouteContext:
    root: Path
    pikpak_runner: object
    subtitle_runner: object
    lib_tags: object = None  # LibraryTags: keeps tags on rename/move
    issue_ticket: object = None  # one-time download tickets, served by GET /api/dl/<ticket>


def _files_ls(req, data, ctx):
    if not set(data) <= {'path', 'show_hidden'}:
        raise ValueError('Expected optional path and show_hidden')
    req._send(200, filemanager_mod.list_dir(
        ctx.root, str(data.get('path') or ''), show_hidden=bool(data.get('show_hidden', False)),
    ))


def _files_mkdir(req, data, ctx):
    if not set(data) <= {'path', 'name'} or 'name' not in data:
        raise ValueError('Expected name and optional parent path')
    if not isinstance(data['name'], str):
        raise ValueError('Invalid folder name')
    parent = str(data.get('path') or '')
    created = filemanager_mod.make_dir(ctx.root, parent, data['name'])
    req._send(201, {'created': created, 'listing': filemanager_mod.list_dir(ctx.root, parent)})


def _files_rename(req, data, ctx):
    if not set(data) <= {'path', 'new_name', 'dest_dir'} or 'path' not in data:
        raise ValueError('Expected path and new_name or dest_dir')
    if not isinstance(data['path'], str):
        raise ValueError('Invalid path')
    if data.get('new_name') is not None and not isinstance(data['new_name'], str):
        raise ValueError('Invalid new_name')
    if data.get('dest_dir') is not None and not isinstance(data['dest_dir'], str):
        raise ValueError('Invalid dest_dir')
    root_resolved = Path(ctx.root).resolve()
    old_rel = filemanager_mod.resolve_entry(
        root_resolved, data['path'], must_exist=True, allow_root=False,
    ).relative_to(root_resolved).as_posix()
    moved = filemanager_mod.rename_or_move(
        ctx.root, data['path'], new_name=data.get('new_name'), dest_dir=data.get('dest_dir'),
    )
    if ctx.lib_tags is not None and isinstance(moved, dict) and moved.get('path'):
        ctx.lib_tags.rename(old_rel, moved['path'])
    req._send(200, {'moved': moved})


def _only_path(data):
    if set(data) != {'path'} or not isinstance(data['path'], str):
        raise ValueError('Expected only path')
    return data['path']


def _files_delete(req, data, ctx):
    req._send(200, filemanager_mod.delete_entry(ctx.root, _only_path(data)))


def _files_read(req, data, ctx):
    req._send(200, filemanager_mod.read_text_file(ctx.root, _only_path(data)))


def _files_save(req, data, ctx):
    if set(data) != {'path', 'content'}:
        raise ValueError('Expected path and content')
    if not isinstance(data['path'], str) or not isinstance(data['content'], str):
        raise ValueError('Invalid path or content')
    req._send(200, filemanager_mod.save_text_file(ctx.root, data['path'], data['content']))


def _files_download(req, data, ctx):
    target = filemanager_mod.resolve_entry(ctx.root, _only_path(data), must_exist=True, allow_root=False)
    if not target.is_file():
        raise ValueError('Only regular files can be downloaded')
    req._send_file(target)


def _files_download_ticket(req, data, ctx):
    target = filemanager_mod.resolve_entry(ctx.root, _only_path(data), must_exist=True, allow_root=False)
    if not target.is_file():
        raise ValueError('Only regular files can be downloaded')
    tok = ctx.issue_ticket(target, 'application/octet-stream', is_vtt=False)
    req._send(200, {'url': f'/api/dl/{tok}', 'name': target.name})


def _pikpak_ls(req, data, ctx):
    if not set(data) <= {'folder', 'token'}:
        raise ValueError('Expected optional folder and token')
    req._send(200, pikpak_mod.list_folder(str(data.get('folder') or ''), str(data.get('token') or '')))


def _gdrive_folders(req, data, ctx):
    if not set(data) <= {'path'} or not isinstance(data.get('path', ''), str):
        raise ValueError('Expected optional path')
    req._send(200, converter_mod.list_drive_folders(data.get('path', '')))


_PULL_KEYS = {
    'id', 'folder', 'subtitle_mode', 'convert_preset', 'enhance_preset',
    'export_dest', 'export_folder', 'delete_source', 'delete_after_export', 'direct_gdrive',
}


def _pikpak_pull(req, data, ctx):
    if not set(data) <= _PULL_KEYS or 'id' not in data:
        raise ValueError('Expected id and optional pull pipeline settings')
    subtitle_mode = str(data.get('subtitle_mode') or 'th')
    direct = data.get('direct_gdrive') is True
    if subtitle_mode == 'th' and not direct:  # a direct Drive copy makes no subtitles
        ctx.subtitle_runner.require_llm_translator()
    task = ctx.pikpak_runner.enqueue(
        str(data['id']),
        folder=str(data.get('folder') or ''),
        subtitle_mode=subtitle_mode,
        convert_preset=str(data.get('convert_preset') or 'none'),
        enhance_preset=str(data.get('enhance_preset') or 'none'),
        export_dest=str(data.get('export_dest') or 'none'),
        export_folder=str(data.get('export_folder') or ''),
        delete_source=bool(data.get('delete_source', False)),
        delete_after_export=bool(data.get('delete_after_export', False)),
        direct_gdrive=direct,
    )
    req._send(202, {'task': task})


def _pikpak_send_folder(req, data, ctx):
    if not set(data) <= {'id', 'folder', 'export_folder'} or 'id' not in data or not all(isinstance(v, str) for v in data.values()):
        raise ValueError('Expected id and optional folder and export_folder')
    task = ctx.pikpak_runner.enqueue_folder(
        data['id'], folder=data.get('folder', ''), export_folder=data.get('export_folder', ''))
    req._send(202, {'task': task})


POST_ROUTES = {
    '/api/files/ls': _files_ls,
    '/api/files/mkdir': _files_mkdir,
    '/api/files/rename': _files_rename,
    '/api/files/delete': _files_delete,
    '/api/files/read': _files_read,
    '/api/files/save': _files_save,
    '/api/files/download': _files_download,
    '/api/files/download-ticket': _files_download_ticket,
    '/api/gdrive/folders': _gdrive_folders,
    '/api/pikpak/ls': _pikpak_ls,
    '/api/pikpak/pull': _pikpak_pull,
    '/api/pikpak/send-folder': _pikpak_send_folder,
}
