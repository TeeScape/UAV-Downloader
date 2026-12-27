"""POST /api/library/* routes (subtitles, enhance, convert, export, streaming, tags, move,
delete, download), split out of server.py.

Each handler takes (req, data, ctx) like routes_files; errors are raised and mapped to HTTP
statuses by server.py's do_POST.
"""
import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import enhance as enhance_mod
from . import library_tags as library_tags_mod
from .library import (
    SUBTITLE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    delete_library_item,
    move_video_bundle,
    read_subtitle_file,
    resolve_safe_path,
    save_subtitle_file,
    scan_library,
    transform_subtitle_file,
)


@dataclass(frozen=True)
class LibraryContext:
    root: Path
    subtitle_runner: object
    groq_store: object
    translator_store: object
    enhance_runner: object
    convert_runner: object
    export_runner: object
    pikpak_runner: object
    sub_search: object
    lib_tags: object
    issue_frame_ticket: Callable
    issue_ticket: Callable
    library_payload: Callable


def _subtitle_read(req, data, ctx):
    if set(data) != {'path'} or not isinstance(data['path'], str):
        raise ValueError('Expected only path')
    req._send(200, read_subtitle_file(ctx.root, data['path']))


def _subtitle_save(req, data, ctx):
    if set(data) != {'path', 'content'}:
        raise ValueError('Expected path and content')
    req._send(200, save_subtitle_file(ctx.root, data['path'], data['content']))


def _subtitle_transform(req, data, ctx):
    allowed_tf_keys = {'path', 'action', 'offset_ms', 'find', 'replace', 'case_sensitive', 'save'}
    if (
        not set(data) <= allowed_tf_keys
        or 'path' not in data
        or 'action' not in data
        or not isinstance(data['path'], str)
        or not isinstance(data['action'], str)
    ):
        raise ValueError('Expected path and action')
    raw_offset = data.get('offset_ms', 0)
    if isinstance(raw_offset, bool) or not isinstance(raw_offset, int):
        raise ValueError('offset_ms must be an integer')
    find_val = data.get('find', '')
    replace_val = data.get('replace', '')
    if not isinstance(find_val, str) or not isinstance(replace_val, str):
        raise ValueError('find and replace must be strings')
    req._send(200, transform_subtitle_file(
        ctx.root,
        data['path'],
        data['action'],
        offset_ms=raw_offset,
        find=find_val,
        replace=replace_val,
        case_sensitive=bool(data.get('case_sensitive', False)),
        save=bool(data.get('save', True)),
    ))


def _subtitle_generate(req, data, ctx):
    allowed_sub_keys = {'path', 'mode', 'asr_engine', 'translator'}
    if (
        not set(data) <= allowed_sub_keys
        or 'path' not in data
        or 'mode' not in data
        or not isinstance(data['path'], str)
        or not isinstance(data['mode'], str)
    ):
        raise ValueError('Expected path and mode')
    asr_engine = data.get('asr_engine', 'auto')
    translator = data.get('translator', 'auto')
    if not isinstance(asr_engine, str) or not isinstance(translator, str):
        raise ValueError('Invalid asr_engine or translator')
    ctx.subtitle_runner.require_translator(data['path'], data['mode'], translator)
    task = ctx.subtitle_runner.start(
        data['path'], data['mode'],
        asr_engine=asr_engine,
        translator=translator,
    )
    req._send(202, {'subtitle_task': task})


def _subtitle_groq(req, data, ctx):
    allowed_groq_keys = {'api_key', 'model'}
    if not set(data) <= allowed_groq_keys or not data:
        raise ValueError('Expected api_key and/or model')
    api_key = data.get('api_key')
    model = data.get('model')
    if api_key is not None and not isinstance(api_key, str):
        raise ValueError('Invalid api_key')
    if model is not None and not isinstance(model, str):
        raise ValueError('Invalid model')
    from uav_downloader.subtitles import engine as subtitle_engine
    status = ctx.groq_store.update(api_key=api_key, model=model)
    status.update(ctx.translator_store.status())
    status['whisper_engine'] = subtitle_engine.active_whisper_engine()
    req._send(200, {'subtitle_capabilities': status})


def _subtitle_translator(req, data, ctx):
    allowed_tx_keys = {'provider', 'openai_api_key', 'openai_model', 'groq_model'}
    if not set(data) <= allowed_tx_keys or not data:
        raise ValueError('Expected translation settings')
    for k in data:
        if not isinstance(data[k], str):
            raise ValueError(f'Invalid {k}')
    from uav_downloader.subtitles import engine as subtitle_engine
    status = ctx.translator_store.update(
        provider=data.get('provider'),
        openai_api_key=data.get('openai_api_key'),
        openai_model=data.get('openai_model'),
        groq_model=data.get('groq_model'),
    )
    status.update(ctx.groq_store.status())
    status['whisper_engine'] = subtitle_engine.active_whisper_engine()
    req._send(200, {'subtitle_capabilities': status})


def _frame(req, data, ctx):
    if not set(data) <= {'path', 'time'} or 'path' not in data or not isinstance(data['path'], str):
        raise ValueError('Expected path and optional time')
    raw_time = data.get('time', 10)
    if isinstance(raw_time, bool) or not isinstance(raw_time, (int, float, str)):
        raise ValueError('Invalid frame timestamp')
    target = resolve_safe_path(ctx.root, data['path'], must_exist=True)
    if target.suffix.lower() not in VIDEO_EXTENSIONS:
        raise ValueError('Frame preview is only supported for video files')
    ts = enhance_mod.parse_timestamp_seconds(raw_time)
    jpeg_bytes, meta = enhance_mod.extract_frame_jpeg(target, ts)
    tok = ctx.issue_frame_ticket(jpeg_bytes)
    req._send(200, {'url': f'/api/frame/{tok}', **meta})


def _enhance(req, data, ctx):
    allowed_keys = {
        'path', 'preset', 'preview',
        'start_time', 'duration', 'detect_face_mosaics',
        'max_clip_length', 'texture_strength', 'compare_side_by_side',
        'segments', 'deinterlace', 'cap_30fps', 'chunk_minutes',
        'delogo_boxes', 'delogo_mode',
    }
    if not set(data) <= allowed_keys or 'path' not in data or 'preset' not in data:
        raise ValueError('Expected path and preset')
    if not isinstance(data['path'], str) or not isinstance(data['preset'], str):
        raise ValueError('Invalid path or preset')
    preview = bool(data.get('preview', False))
    opts = {
        k: data[k] for k in (
            'start_time', 'duration', 'detect_face_mosaics',
            'max_clip_length', 'texture_strength', 'compare_side_by_side',
            'segments', 'deinterlace', 'cap_30fps', 'chunk_minutes',
            'delogo_boxes', 'delogo_mode',
        ) if k in data
    }
    task = ctx.enhance_runner.enqueue(data['path'], data['preset'], preview=preview, options=opts)
    req._send(202, {'enhance_task': task})


def _convert(req, data, ctx):
    allowed_keys = {
        'path', 'preset', 'delete_source',
        'then_enhance', 'then_subtitle', 'export_dest', 'export_folder',
        'delete_after_export', 'sub_path', 'font_size', 'start_time', 'end_time',
    }
    if not set(data) <= allowed_keys or 'path' not in data:
        raise ValueError('Expected path and optional convert settings')
    if not isinstance(data['path'], str):
        raise ValueError('Invalid path')
    sub_path_val = data.get('sub_path', '')
    if not isinstance(sub_path_val, str):
        raise ValueError('Invalid sub_path')
    font_size_val = data.get('font_size', 22)
    if isinstance(font_size_val, bool) or not isinstance(font_size_val, int):
        raise ValueError('Invalid font_size')
    task = ctx.convert_runner.enqueue(
        data['path'],
        str(data.get('preset') or 'mp4_smart'),
        delete_source=bool(data.get('delete_source', False)),
        then_enhance=str(data.get('then_enhance') or 'none'),
        then_subtitle=str(data.get('then_subtitle') or 'none'),
        export_dest=str(data.get('export_dest') or 'none'),
        export_folder=str(data.get('export_folder') or ''),
        delete_after_export=bool(data.get('delete_after_export', False)),
        sub_path=sub_path_val,
        font_size=font_size_val,
        start_time=data.get('start_time'),
        end_time=data.get('end_time'),
    )
    req._send(202, {'convert_task': task})


def _export(req, data, ctx):
    allowed_keys = {'path', 'dest', 'remote_folder', 'include_subtitles', 'delete_after_export', 'flat'}
    if not set(data) <= allowed_keys or 'path' not in data or 'dest' not in data:
        raise ValueError('Expected path and dest')
    if not isinstance(data['path'], str) or not isinstance(data['dest'], str):
        raise ValueError('Invalid path or dest')
    task = ctx.export_runner.enqueue(
        data['path'],
        data['dest'],
        remote_folder=str(data.get('remote_folder') or ''),
        include_subtitles=bool(data.get('include_subtitles', True)),
        delete_after_export=bool(data.get('delete_after_export', False)),
        picked=bool(data.get('remote_folder')),
        flat=data.get('flat') is True,
    )
    req._send(202, {'export_task': task})


def _cancel(req, data, ctx):
    if set(data) != {'kind'} or not isinstance(data['kind'], str):
        raise ValueError('Expected kind')
    kind = data['kind'].strip().lower()
    runners = {
        'convert': ctx.convert_runner,
        'subtitle': ctx.subtitle_runner,
        'enhance': ctx.enhance_runner,
        'export': ctx.export_runner,
        'pikpak': ctx.pikpak_runner,
    }
    if kind not in runners:
        raise ValueError('Unsupported task kind')
    snap = runners[kind].cancel()
    req._send(200, {'kind': kind, 'task': snap})


def _stream_ticket(req, data, ctx):
    if set(data) != {'path'} or not isinstance(data['path'], str):
        raise ValueError('Expected only path')
    target = resolve_safe_path(ctx.root, data['path'], must_exist=True)
    if target.suffix.lower() not in VIDEO_EXTENSIONS:
        raise ValueError('Only video files can be streamed')
    mime = mimetypes.guess_type(target.name)[0] or 'video/mp4'
    vid_tok = ctx.issue_ticket(target, mime, is_vtt=False)
    subs = []
    for cand in sorted(target.parent.iterdir()):
        if cand.is_file() and cand.suffix.lower() in SUBTITLE_EXTENSIONS:
            if cand.name.startswith(target.stem + '.') or cand.stem == target.stem:
                lang = cand.name[len(target.stem) + 1:-len(cand.suffix)] if cand.name.startswith(target.stem + '.') else 'sub'
                sub_tok = ctx.issue_ticket(cand, 'text/vtt; charset=utf-8', is_vtt=True)
                subs.append({
                    'lang': lang or 'sub',
                    'label': (lang or 'sub').upper(),
                    'url': f'/api/stream/{sub_tok}',
                })
    req._send(200, {
        'name': target.name,
        'video_url': f'/api/stream/{vid_tok}',
        'subtitles': subs,
    })


def _subsearch(req, data, ctx):
    if not set(data) <= {'q', 'lang'} or 'q' not in data:
        raise ValueError('Expected q and optional lang')
    lang = data.get('lang', '')
    if not isinstance(lang, str):
        raise ValueError('Invalid lang')
    videos = scan_library(ctx.root).get('videos', [])
    req._send(200, ctx.sub_search.search(videos, data['q'], lang))


def _tags(req, data, ctx):
    if not set(data) <= {'paths', 'add', 'remove'} or not isinstance(data.get('paths'), list):
        raise ValueError('Expected paths with add and/or remove')
    rels = []
    for p in data['paths'][:library_tags_mod.MAX_PATHS_PER_CALL + 1]:
        if not isinstance(p, str):
            raise ValueError('Invalid path')
        target = resolve_safe_path(ctx.root, p, must_exist=True)
        if target.suffix.lower() not in VIDEO_EXTENSIONS:
            raise ValueError('Only videos can be tagged')
        rels.append(target.relative_to(ctx.root.resolve()).as_posix())
    req._send(200, ctx.lib_tags.update(rels, data.get('add'), data.get('remove')))


def _move(req, data, ctx):
    if not set(data) <= {'path', 'folder', 'name'} or 'path' not in data:
        raise ValueError('Expected path and optional folder/name')
    old_rel = resolve_safe_path(ctx.root, data['path'], must_exist=True).relative_to(
        ctx.root.resolve()).as_posix()
    moved = move_video_bundle(
        ctx.root,
        data['path'],
        new_folder=data.get('folder'),
        new_stem=data.get('name'),
    )
    ctx.lib_tags.rename(old_rel, moved['path'])
    req._send(200, ctx.library_payload())


def _delete(req, data, ctx):
    if not set(data) <= {'path', 'include_sidecars'} or 'path' not in data:
        raise ValueError('Expected path')
    include = bool(data.get('include_sidecars', False))
    delete_library_item(ctx.root, data['path'], include_sidecars=include)
    req._send(200, ctx.library_payload())


def _download(req, data, ctx):
    if set(data) != {'path'} or not isinstance(data['path'], str):
        raise ValueError('Expected only path')
    target = resolve_safe_path(ctx.root, data['path'], must_exist=True)
    if target.suffix.lower() not in (VIDEO_EXTENSIONS | SUBTITLE_EXTENSIONS):
        raise ValueError('File type cannot be downloaded')
    req._send_file(target)


def _download_ticket(req, data, ctx):
    if set(data) != {'path'} or not isinstance(data['path'], str):
        raise ValueError('Expected only path')
    target = resolve_safe_path(ctx.root, data['path'], must_exist=True)
    if target.suffix.lower() not in (VIDEO_EXTENSIONS | SUBTITLE_EXTENSIONS):
        raise ValueError('File type cannot be downloaded')
    tok = ctx.issue_ticket(target, 'application/octet-stream', is_vtt=False)
    req._send(200, {'url': f'/api/dl/{tok}', 'name': target.name})


POST_ROUTES = {
    '/api/library/subtitle/read': _subtitle_read,
    '/api/library/subtitle/save': _subtitle_save,
    '/api/library/subtitle/transform': _subtitle_transform,
    '/api/library/subtitle/generate': _subtitle_generate,
    '/api/library/subtitle/groq': _subtitle_groq,
    '/api/library/subtitle/translator': _subtitle_translator,
    '/api/library/frame': _frame,
    '/api/library/enhance': _enhance,
    '/api/library/convert': _convert,
    '/api/library/export': _export,
    '/api/library/cancel': _cancel,
    '/api/library/stream-ticket': _stream_ticket,
    '/api/library/subsearch': _subsearch,
    '/api/library/tags': _tags,
    '/api/library/move': _move,
    '/api/library/delete': _delete,
    '/api/library/download': _download,
    '/api/library/download-ticket': _download_ticket,
}
