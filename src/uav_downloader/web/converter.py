"""Smart FFmpeg video converter (MKV/AVI -> MP4) and Cloud Export (PikPak / Google Drive).

Adapted from convertor/backend/data/presets.json (`copy_compatible`),
convertor/backend/core/pikpak.py, and convertor/backend/core/gdrive.py.
Uses temp files / active stream draining to avoid subprocess pipe deadlocks.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable

from .library import (
    IMAGE_EXTENSIONS, PHOTO_EXTENSIONS, SUBTITLE_EXTENSIONS, VIDEO_EXTENSIONS, fit_stem, output_path, resolve_safe_path, sanitize_segment,
)
from .drive_target import (
    DriveFileExists, drive_args, drive_hint, drive_join, drive_parts, is_picked, drive_reason, split_target, worth_retry,
)
from .errors import get_logger, log_failure, public_error
from .photo_batch import PhotoBatch
from .runner_pause import ExportStep, ResumableRunner

_log = get_logger('web.converter')

_OUT_TIME_US_RE = re.compile(r'^out_time_us=(\d+)$')
_PCT_RE = re.compile(r'(\d{1,3})%')
_REMOTE_RE = re.compile(r'^[A-Za-z0-9_.-]{1,64}$')
_EXPORT_DESTS = frozenset({'none', 'pikpak', 'gdrive', 'both'})

CONVERT_PRESETS: dict[str, dict[str, Any]] = {
    'mp4_smart': {
        'label': 'Smart MP4 (auto remux or H.264)',
        'ext': '.mp4',
        'mode': 'smart',
        'crf': 20,
        'preset': 'medium',
        'audio_bitrate': '192k',
    },
    'mp4_h264': {
        'label': 'MP4 H.264 (CRF 20, universal)',
        'ext': '.mp4',
        'mode': 'h264',
        'crf': 20,
        'preset': 'medium',
        'audio_bitrate': '192k',
    },
    'mp4_h264_1080p': {
        'label': 'MP4 H.264 1080p (downscale if larger)',
        'ext': '.mp4',
        'mode': 'h264_1080p',
        'crf': 20,
        'preset': 'medium',
        'audio_bitrate': '192k',
    },
    'mp4_hevc': {
        'label': 'MP4 HEVC / H.265 (smaller size)',
        'ext': '.mp4',
        'mode': 'hevc',
        'crf': 24,
        'preset': 'medium',
        'audio_bitrate': '192k',
    },
    'mp4_remux': {
        'label': 'MP4 Remux Copy (fastest, no re-encode)',
        'ext': '.mp4',
        'mode': 'remux',
    },
    'mux_softsub': {
        'label': 'Mux Softsub into MP4 (fast copy)',
        'ext': '.mp4',
        'mode': 'mux_softsub',
        'crf': 20,
        'preset': 'medium',
        'audio_bitrate': '192k',
    },
    'burn_hardsub': {
        'label': 'Burn Hardsub into MP4 (H.264)',
        'ext': '.mp4',
        'mode': 'burn_hardsub',
        'crf': 20,
        'preset': 'medium',
        'audio_bitrate': '192k',
    },
    'trim_lossless': {
        'label': 'Lossless Trim / Cut (fast copy)',
        'ext': '.mp4',
        'mode': 'trim_lossless',
    },
}

_COPY_COMPAT_VCODECS = frozenset({'h264'})
_COPY_COMPAT_PIX_FMTS = frozenset({'yuv420p', 'yuvj420p'})
_COPY_COMPAT_ACODECS = frozenset({'aac'})

_gdrive_cache: dict[str, Any] = {'key': None, 'at': 0.0, 'value': False}


def rclone_bin() -> str:
    return (
        os.environ.get('UAV_RCLONE', '').strip()
        or os.environ.get('CONVERTOR_RCLONE', '').strip()
        or 'rclone'
    )


def gdrive_remote() -> str:
    name = (
        os.environ.get('UAV_GDRIVE_REMOTE', '').strip()
        or os.environ.get('CONVERTOR_GDRIVE_REMOTE', '').strip()
        or 'gdrive'
    )
    return name if _REMOTE_RE.match(name) else 'gdrive'


def default_cloud_folder(kind: str = 'gdrive') -> str:
    if kind == 'pikpak':
        raw = os.environ.get('UAV_PIKPAK_FOLDER', '').strip() or 'converted'
    else:
        raw = (
            os.environ.get('UAV_GDRIVE_FOLDER', '').strip()
            or os.environ.get('CONVERTOR_GDRIVE_FOLDER', '').strip()
            or 'converted'
        )
    cleaned = raw.strip('/ ')
    if not cleaned or cleaned.startswith('-') or '..' in cleaned:
        return 'converted'
    return cleaned


def list_drive_folders(path: str = '') -> dict[str, Any]:
    """Folders inside a Drive folder; ``exists`` is False for one that is not there yet."""
    path = path or default_cloud_folder('gdrive')
    folder_id, _, below = split_target(path)
    if not gdrive_available():
        raise ValueError(f'Google Drive rclone remote "{gdrive_remote()}:" is not configured')
    try:
        proc = subprocess.run(
            [rclone_bin(), 'lsjson', *drive_args(gdrive_remote(), path), '--dirs-only', '--no-mimetype'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=60)
    except subprocess.TimeoutExpired:
        raise ValueError('Google Drive did not answer in time. Try again.') from None
    out: dict[str, Any] = {'parts': drive_parts(path), 'folders': [], 'exists': True}
    if proc.returncode != 0:
        missing = proc.returncode == 3 or b'directory not found' in proc.stderr.lower()
        if missing and (below or not folder_id):
            return {**out, 'exists': False}
        _log.warning('Listing Drive folders failed: rclone exit %s', proc.returncode)
        raise ValueError(drive_hint(proc.stderr.decode('utf-8', 'replace').splitlines())
                         or 'Could not read the Google Drive folders. Try again.')
    # Two folders may share a name: the ID tells them apart, the date helps the reader to.
    # The ID of a shortcut is "folder<tab>shortcut".
    out['folders'] = sorted(
        ({'name': str(i['Name']), 'id': str(i.get('ID') or '').split('\t')[0], 'modified': str(i.get('ModTime') or '')[:10]}
         for i in json.loads(proc.stdout or b'[]')), key=lambda f: (f['name'].casefold(), f['modified']))
    return out


def drive_sizes(target: str) -> dict[str, set[int]] | None:
    """{file name: sizes} of one Drive folder, None when the folder is not there."""
    try:
        proc = subprocess.run(
            [rclone_bin(), 'lsjson', *drive_args(gdrive_remote(), target), '--files-only', '--no-modtime', '--no-mimetype'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.SubprocessError):
        raise ValueError('Google Drive did not answer') from None
    if proc.returncode == 3:
        return None
    if proc.returncode != 0:
        raise ValueError(drive_hint(proc.stderr.decode('utf-8', 'replace').splitlines()) or 'Could not read the Google Drive folder')
    out: dict[str, set[int]] = {}
    for entry in json.loads(proc.stdout or b'[]'):
        out.setdefault(str(entry['Name']), set()).add(int(entry.get('Size') or 0))
    return out


def on_drive(target: str, name: str, size: int) -> bool:
    """Is a file of this name and size in that Drive folder? False when Drive cannot say."""
    try:
        return size in (drive_sizes(target) or {}).get(name, ())
    except ValueError:
        return False


def _rclone_config_candidates() -> list[Path]:
    explicit = os.environ.get('RCLONE_CONFIG', '').strip()
    if explicit:
        return [Path(explicit).expanduser()]
    out: list[Path] = []
    xdg = os.environ.get('XDG_CONFIG_HOME', '').strip()
    if xdg:
        out.append(Path(xdg).expanduser() / 'rclone' / 'rclone.conf')
    home = Path.home()
    out.append(home / '.config' / 'rclone' / 'rclone.conf')
    out.append(home / '.rclone.conf')
    return out


def gdrive_available(*, fresh: bool = False) -> bool:
    exe = rclone_bin()
    rem = gdrive_remote()
    cfg_env = os.environ.get('RCLONE_CONFIG', '').strip()
    key = (exe, rem, cfg_env)
    now = time.monotonic()
    if not fresh and _gdrive_cache['key'] == key and now - _gdrive_cache['at'] < 30.0:
        return bool(_gdrive_cache['value'])
    ok = False
    if shutil.which(exe) is not None:
        env_key = f"RCLONE_CONFIG_{rem.replace('-', '_').replace('.', '_').upper()}_TYPE"
        if os.environ.get(env_key, '').strip():
            ok = True
        else:
            cfg_file = next((p for p in _rclone_config_candidates() if p.is_file()), None)
            if cfg_file is not None:
                try:
                    raw = cfg_file.read_text(encoding='utf-8', errors='replace')
                except OSError:
                    raw = ''
                lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
                if lines and lines[0].startswith('RCLONE_ENCRYPT_V0'):
                    try:
                        proc = subprocess.run(
                            [exe, 'listremotes'],
                            stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL,
                            stdin=subprocess.DEVNULL,
                            timeout=10,
                        )
                        stdout = getattr(proc, 'stdout', None)
                        if proc.returncode == 0 and isinstance(stdout, (bytes, bytearray)):
                            names = {
                                ln.strip().rstrip(':')
                                for ln in stdout.decode('utf-8', 'replace').splitlines()
                                if ln.strip()
                            }
                            ok = rem in names
                    except (OSError, subprocess.SubprocessError):
                        ok = False
                else:
                    header = f'[{rem}]'
                    ok = any(ln == header for ln in lines)
    _gdrive_cache.update(key=key, at=now, value=ok)
    return ok


def cloud_capabilities() -> dict[str, Any]:
    from . import pikpak as pikpak_mod
    return {
        'ffmpeg_available': shutil.which('ffmpeg') is not None,
        'pikpak_available': pikpak_mod.available(),
        'pikpak_folder': default_cloud_folder('pikpak'),
        'gdrive_available': gdrive_available(),
        'gdrive_remote': gdrive_remote(),
        'gdrive_folder': default_cloud_folder('gdrive'),
    }


def probe_streams(path: Path) -> dict[str, Any]:
    """Probe primary video/audio codecs, pix_fmt, height, and duration_s."""
    ffprobe = shutil.which('ffprobe')
    result: dict[str, Any] = {
        'vcodec': '',
        'pix_fmt': '',
        'height': 0,
        'acodec': '',
        'has_audio': False,
        'duration_s': 0.0,
    }
    if not ffprobe:
        return result
    try:
        proc = subprocess.run(
            [
                ffprobe, '-v', 'error',
                '-show_entries', 'format=duration:stream=codec_type,codec_name,pix_fmt,height',
                '-of', 'json', str(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            text=True,
            timeout=15,
        )
        data = json.loads(proc.stdout or '{}')
        fmt = data.get('format') or {}
        try:
            result['duration_s'] = max(0.0, float(fmt.get('duration') or 0.0))
        except (TypeError, ValueError):
            pass
        for st in data.get('streams') or []:
            ctype = st.get('codec_type')
            if ctype == 'video' and not result['vcodec']:
                result['vcodec'] = str(st.get('codec_name') or '').lower()
                result['pix_fmt'] = str(st.get('pix_fmt') or '').lower()
                try:
                    result['height'] = int(st.get('height') or 0)
                except (TypeError, ValueError):
                    pass
            elif ctype == 'audio' and not result['has_audio']:
                result['has_audio'] = True
                result['acodec'] = str(st.get('codec_name') or '').lower()
    except Exception:
        pass
    return result


_LANG_MAP: dict[str, tuple[str, str]] = {
    'th': ('tha', 'Thai'),
    'ja': ('jpn', 'Japanese'),
    'jp': ('jpn', 'Japanese'),
    'en': ('eng', 'English'),
    'zh': ('zho', 'Chinese'),
}


def _subtitle_lang_meta(sub_path: Path) -> tuple[str, str]:
    parts = sub_path.stem.rsplit('.', 1)
    if len(parts) == 2:
        code = parts[1].strip().lower()
        if code in _LANG_MAP:
            return _LANG_MAP[code]
    return ('und', 'Subtitle')


def _pick_subtitle_for_video(video: Path, sub_path: Path | None = None) -> Path:
    if sub_path is not None:
        if not sub_path.is_file() or sub_path.suffix.lower() not in SUBTITLE_EXTENSIONS:
            raise ValueError('Subtitle file not found')
        return sub_path
    for lang in ('th', 'ja', 'en', 'zh'):
        cand = video.with_name(f'{video.stem}.{lang}.srt')
        if cand.is_file():
            return cand
    for entry in sorted(video.parent.iterdir()):
        if entry.is_file() and entry.suffix.lower() in SUBTITLE_EXTENSIONS and entry.name.startswith(video.stem + '.'):
            return entry
    raise ValueError('No .srt subtitle found for this video')


def _escape_ffmpeg_filter_path(path: Path) -> str:
    s = path.as_posix()
    return (
        s.replace('\\', '\\\\')
        .replace(':', '\\:')
        .replace("'", "\\'")
        .replace('[', '\\[')
        .replace(']', '\\]')
        .replace(',', '\\,')
    )


def build_convert_argv(
    src: Path,
    dst: Path,
    preset: str,
    stream_info: dict[str, Any] | None = None,
    *,
    sub_path: Path | None = None,
    font_size: int = 22,
    start_time: float | None = None,
    end_time: float | None = None,
) -> tuple[list[str], str]:
    """Build ffmpeg argv and return ``(argv, strategy_label)``."""
    if preset not in CONVERT_PRESETS:
        raise ValueError(f'Unsupported convert preset: {preset}')
    spec = CONVERT_PRESETS[preset]
    mode = spec['mode']
    info = stream_info or {}
    ffmpeg = shutil.which('ffmpeg') or 'ffmpeg'

    if mode == 'trim_lossless':
        st = float(start_time or 0.0)
        et = float(end_time) if end_time is not None else None
        if st < 0:
            raise ValueError('Start time must be >= 0')
        if et is not None and et <= st:
            raise ValueError('End time must be greater than start time')
        if st == 0.0 and et is None:
            raise ValueError('Specify a start time and/or end time to trim')
        argv = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-progress', 'pipe:1', '-nostats']
        if st > 0.0:
            argv += ['-ss', f'{st:.3f}']
        argv += ['-i', str(src)]
        if et is not None:
            argv += ['-t', f'{(et - st):.3f}']
        argv += ['-map', '0:v:0', '-map', '0:a:0?', '-c', 'copy', '-avoid_negative_ts', 'make_zero', '-movflags', '+faststart', str(dst)]
        return argv, 'trim_lossless_copy'

    if mode in {'mux_softsub', 'burn_hardsub'}:
        if sub_path is None:
            raise ValueError('Subtitle path is required for muxing')
        v_copy = (
            info.get('vcodec') in _COPY_COMPAT_VCODECS
            and info.get('pix_fmt') in _COPY_COMPAT_PIX_FMTS
        )
        a_copy = (not info.get('has_audio')) or (info.get('acodec') in _COPY_COMPAT_ACODECS)
        if mode == 'mux_softsub':
            lang3, title = _subtitle_lang_meta(sub_path)
            argv = [
                ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
                '-progress', 'pipe:1', '-nostats',
                '-i', str(src),
                '-i', str(sub_path),
                '-map', '0:v:0',
                '-map', '0:a:0?',
                '-map', '1:0',
            ]
            if v_copy:
                argv += ['-c:v', 'copy']
            else:
                argv += ['-c:v', 'libx264', '-crf', str(spec['crf']), '-preset', str(spec['preset']), '-pix_fmt', 'yuv420p']
            if info.get('has_audio', True):
                if a_copy:
                    argv += ['-c:a', 'copy']
                else:
                    argv += ['-c:a', 'aac', '-b:a', str(spec['audio_bitrate'])]
            argv += [
                '-c:s', 'mov_text',
                '-metadata:s:s:0', f'language={lang3}',
                '-metadata:s:s:0', f'title={title}',
                '-disposition:s:0', 'default',
                '-movflags', '+faststart',
                str(dst),
            ]
            return argv, 'mux_softsub_copy' if (v_copy and a_copy) else 'mux_softsub_transcode'

        clamped_size = max(14, min(44, int(font_size or 22)))
        sub_escaped = _escape_ffmpeg_filter_path(sub_path)
        style = f'FontSize={clamped_size},PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2,Shadow=1'
        vf = f"subtitles='{sub_escaped}':force_style='{style}'"
        argv = [
            ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
            '-progress', 'pipe:1', '-nostats',
            '-i', str(src),
            '-map', '0:v:0',
            '-map', '0:a:0?',
            '-vf', vf,
            '-c:v', 'libx264',
            '-crf', str(spec['crf']),
            '-preset', str(spec['preset']),
            '-pix_fmt', 'yuv420p',
        ]
        if info.get('has_audio', True):
            if a_copy:
                argv += ['-c:a', 'copy']
            else:
                argv += ['-c:a', 'aac', '-b:a', str(spec['audio_bitrate'])]
        argv += ['-movflags', '+faststart', str(dst)]
        return argv, 'burn_hardsub'

    argv = [
        ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
        '-progress', 'pipe:1', '-nostats',
        '-i', str(src),
        '-map', '0:v:0',
        '-map', '0:a:0?',
    ]

    if mode == 'remux':
        argv += ['-c', 'copy', '-movflags', '+faststart', str(dst)]
        return argv, 'remux_copy'

    if mode == 'smart':
        v_copy = (
            info.get('vcodec') in _COPY_COMPAT_VCODECS
            and info.get('pix_fmt') in _COPY_COMPAT_PIX_FMTS
        )
        a_copy = (not info.get('has_audio')) or (info.get('acodec') in _COPY_COMPAT_ACODECS)
        if v_copy:
            argv += ['-c:v', 'copy']
        else:
            argv += [
                '-c:v', 'libx264',
                '-crf', str(spec['crf']),
                '-preset', str(spec['preset']),
                '-pix_fmt', 'yuv420p',
            ]
        if info.get('has_audio', True):
            if a_copy:
                argv += ['-c:a', 'copy']
            else:
                argv += ['-c:a', 'aac', '-b:a', str(spec['audio_bitrate'])]
        argv += ['-movflags', '+faststart', str(dst)]
        if v_copy and a_copy:
            return argv, 'smart_remux'
        if v_copy:
            return argv, 'smart_video_copy_audio_aac'
        return argv, 'smart_transcode_h264'

    if mode == 'h264':
        argv += [
            '-c:v', 'libx264',
            '-crf', str(spec['crf']),
            '-preset', str(spec['preset']),
            '-pix_fmt', 'yuv420p',
            '-c:a', 'aac', '-b:a', str(spec['audio_bitrate']),
            '-movflags', '+faststart',
            str(dst),
        ]
        return argv, 'transcode_h264'

    if mode == 'h264_1080p':
        argv += [
            '-vf', "scale=-2:'min(ih,1080)'",
            '-c:v', 'libx264',
            '-crf', str(spec['crf']),
            '-preset', str(spec['preset']),
            '-pix_fmt', 'yuv420p',
            '-c:a', 'aac', '-b:a', str(spec['audio_bitrate']),
            '-movflags', '+faststart',
            str(dst),
        ]
        return argv, 'transcode_h264_1080p'

    if mode == 'hevc':
        argv += [
            '-c:v', 'libx265',
            '-crf', str(spec['crf']),
            '-preset', str(spec['preset']),
            '-pix_fmt', 'yuv420p',
            '-tag:v', 'hvc1',
            '-c:a', 'aac', '-b:a', str(spec['audio_bitrate']),
            '-movflags', '+faststart',
            str(dst),
        ]
        return argv, 'transcode_hevc'

    raise ValueError(f'Unknown convert mode: {mode}')


def _copy_sidecars(src_video: Path, dst_video: Path) -> None:
    parent = src_video.parent
    old_stem = src_video.stem
    new_stem = dst_video.stem
    if not parent.is_dir() or old_stem == new_stem:
        return
    for entry in parent.iterdir():
        if not entry.is_file() or entry == src_video or entry == dst_video:
            continue
        is_sub = entry.suffix.lower() in SUBTITLE_EXTENSIONS
        is_info = entry.name == old_stem + '.info.json'
        if (is_sub or is_info) and entry.name.startswith(old_stem + '.'):
            target = dst_video.parent / (new_stem + entry.name[len(old_stem):])
            if not target.exists():
                try:
                    shutil.copy2(entry, target)
                except OSError:
                    pass


_LANG_TAG_RE = re.compile(r'[A-Za-z]{2,3}(?:-[A-Za-z]{2,4})?')


def _is_own_subtitle(name: str, stem: str) -> bool:
    """``stem.srt`` or ``stem.<lang>.srt`` -- not ``stem.demosaic-hq.th.srt``."""
    base, ext = os.path.splitext(name)
    if ext.lower() not in SUBTITLE_EXTENSIONS:
        return False
    if base == stem:
        return True
    return base.startswith(stem + '.') and bool(_LANG_TAG_RE.fullmatch(base[len(stem) + 1:]))


def _collect_export_files(video_path: Path, include_subtitles: bool) -> list[Path]:
    """The video first, then its own subtitles, cover and ``.info.json``."""
    files = [video_path]
    if include_subtitles and video_path.parent.is_dir():
        stem = video_path.stem
        for entry in sorted(video_path.parent.iterdir()):
            if (
                entry.is_file()
                and (
                    (entry.suffix.lower() in SUBTITLE_EXTENSIONS and _is_own_subtitle(entry.name, stem))
                    or (entry.suffix.lower() in IMAGE_EXTENSIONS and entry.stem == stem)
                    or entry.name == stem + '.info.json'
                )
            ):
                files.append(entry)
    return files


def ensure_pikpak_folder(folder_path: str) -> str:
    """Resolve/create nested folder path (e.g. ``converted/Yua Mikami``) in PikPak."""
    from . import pikpak as pikpak_mod
    parts = [sanitize_segment(p) for p in str(folder_path or '').split('/') if p.strip()]
    if not parts:
        parts = [default_cloud_folder('pikpak')]
    parent_id = ''
    for part in parts:
        ls_args = ['ls'] + ([parent_id] if parent_id else []) + ['--raw', '--type', 'folder', '-l', '500']
        listing = pikpak_mod.parse_listing(pikpak_mod.run_cli(*ls_args))
        found = ''
        for item in listing['items']:
            if item['name'] == part and item['kind'] == 'folder':
                found = item['id']
                break
        if not found:
            mk_args = ['mkdir', part] + (['-p', parent_id] if parent_id else []) + ['-F', 'json']
            out = pikpak_mod.run_cli(*mk_args)
            try:
                data = json.loads(out or '{}')
                found = str(data.get('id') or (data.get('file') or {}).get('id') or '')
            except ValueError:
                found = ''
            if not found:
                listing = pikpak_mod.parse_listing(pikpak_mod.run_cli(*ls_args))
                for item in listing['items']:
                    if item['name'] == part and item['kind'] == 'folder':
                        found = item['id']
                        break
        if not found:
            raise ValueError(f'Could not create PikPak folder: {part}')
        parent_id = found
    return parent_id


def _upload_file_to_pikpak(
    src: Path,
    parent_id: str,
    on_proc: Callable[[Any], None] | None = None,
) -> None:
    from . import pikpak as pikpak_mod
    out_file = tempfile.TemporaryFile(mode='w+b')
    err_file = tempfile.TemporaryFile(mode='w+b')
    try:
        cmd = [pikpak_mod.cli_bin(), 'upload', str(src), '-p', parent_id, '-F', 'json']
        proc = subprocess.Popen(
            cmd, stdout=out_file, stderr=err_file, stdin=subprocess.DEVNULL,
        )
        if on_proc is not None:
            on_proc(proc)
        try:
            proc.wait(timeout=6 * 3600)
        finally:
            if on_proc is not None:
                on_proc(None)
        if proc.returncode != 0:
            err_file.seek(0)
            err = err_file.read(65536).decode('utf-8', 'replace')
            raise ValueError(f'PikPak upload failed: {pikpak_mod.cli_reason(err)}')
    finally:
        for fh in (out_file, err_file):
            try:
                fh.close()
            except OSError:
                pass


def _upload_file_to_gdrive(
    src: Path,
    folder_path: str,
    on_pct: Callable[[int], None] | None = None,
    on_proc: Callable[[Any], None] | None = None,
    *,
    keep_existing: bool = False,
) -> None:
    """``keep_existing``: fail rather than replace a different file of the same name."""
    exe = rclone_bin()
    rem = gdrive_remote()
    if keep_existing:
        # rclone 1.60 (on the server) ignores --immutable for a single file, so this copies
        # "the folder, but only this name", with the name on stdin (no pattern characters).
        what = ['copy', str(src.parent), *drive_args(rem, folder_path), '--files-from-raw', '-',
                '--no-traverse', '--immutable']
        if not src.is_file():  # a missing name would be skipped without an error
            raise ValueError('The file is gone')
    else:
        what = ['copyto', str(src), *drive_args(rem, drive_join(folder_path, src.name))]
    cmd = [
        exe, *what,
        '--stats', '1s', '--stats-one-line',
        '--stats-log-level', 'NOTICE', '--log-level', 'NOTICE',
        '--drive-skip-gdocs',
    ]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        stdin=subprocess.PIPE if keep_existing else subprocess.DEVNULL,
        text=True,
        errors='replace',
    )
    if on_proc is not None:
        on_proc(proc)
    tail: list[str] = []
    try:
        if keep_existing:
            try:
                proc.stdin.write(src.name + '\n')
                proc.stdin.close()
            except OSError:
                pass  # rclone already ended; its exit code says why
        assert proc.stderr is not None
        for line in proc.stderr:
            text = line.strip()
            if not text:
                continue
            tail.append(text)
            del tail[:-12]
            hits = _PCT_RE.findall(text)
            if hits and on_pct is not None:
                on_pct(min(99, int(hits[-1])))
        proc.wait()
    finally:
        if on_proc is not None:
            on_proc(None)
    if proc.returncode != 0:
        if keep_existing and any('immutable' in line.lower() for line in tail):
            raise DriveFileExists
        raise ValueError(f'Google Drive upload failed: {drive_reason(tail, proc.returncode)}')
    if keep_existing:
        # rclone skips a listed name it cannot match (one with U+201B, its quote sign) and still
        # ends well; the caller may delete the local file next, so look.
        try:
            there = drive_sizes(folder_path) or {}
        except ValueError as exc:
            raise ValueError(f'The upload could not be checked on Google Drive; send it again ({exc})') from None
        if src.stat().st_size not in there.get(src.name, ()):
            raise ValueError('Google Drive upload failed: the file did not arrive. If its name has unusual characters, rename it')


class CloudExportRunner(ResumableRunner):
    """Single-worker queued background uploader to PikPak and/or Google Drive.

    After a restart rclone skips a file that already arrived, so a repeat is cheap.
    A failed upload waits in `_waiting` and is tried again after each of RETRY_DELAYS; only
    the last failure is reported. Images are not: they are sent and reported as a batch.
    """

    KIND = 'export'
    RETRY_DELAYS: tuple[float, ...] = (300.0, 1800.0, 7200.0)

    def __init__(self, root: Path, *, notifier=None, history=None, task_store=None):
        self.root = Path(root).resolve()
        self._notifier = notifier
        self._history = history
        self._photos = PhotoBatch(self.KIND, notifier, history)
        self._waiting: list[dict[str, Any]] = []
        self._retry_timer: threading.Timer | None = None
        self._init_resume(task_store)
        # rel_path -> bool: another task still needs the local file, so auto-clean keeps it.
        self.in_use: Callable[[str], bool] = lambda rel_path: False
        # Called with the Drive path of each video that finished uploading.
        self.on_uploaded: Callable[[str], None] = lambda remote_path: None
        self._lock = threading.RLock()
        self._state: dict[str, Any] = {'status': 'idle', 'queued': 0}
        self._queue: list[dict[str, Any]] = []
        self._thread: threading.Thread | None = None
        self._cancelled = threading.Event()
        self._active_proc: Any = None

    def _save_item(self, item: dict[str, Any]) -> dict[str, Any]:
        return {'path': item['rel_path'], **{key: item[key] for key in (
            'dest', 'remote_folder', 'include_subtitles', 'delete_after_export', 'also_delete', 'picked', 'flat')},
                **({key: item[key] for key in ('tries', 'retry_at', 'sent', 'error')} if item['tries'] else {})}

    def _restore_item(self, saved: dict[str, Any]) -> None:
        self.enqueue(saved['path'], saved['dest'], remote_folder=saved['remote_folder'],
                     include_subtitles=saved['include_subtitles'], delete_after_export=saved['delete_after_export'],
                     also_delete=saved.get('also_delete', ''), picked=saved.get('picked', False), flat=saved.get('flat', False),
                     _again={key: saved[key] for key in ('tries', 'retry_at', 'sent', 'error')} if saved.get('tries') else None)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            snap = dict(self._state)
            snap['queued'] = len(self._queue)
            return snap

    def cancel(self) -> dict[str, Any]:
        with self._lock:
            self._queue.clear()
            self._waiting.clear()
            self._cancelled.set()
            self._current = None  # a cancelled task must not come back after a restart
            self._persist_locked()
            if self._state.get('status') == 'running':
                self._state['stage'] = 'cancelling'
            proc = self._active_proc
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
        return self.snapshot()

    def _arm_locked(self) -> None:
        """Wake up when the next waiting upload is due."""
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

    def retry_now(self, item: dict[str, Any]) -> None:
        with self._lock:
            item['retry_at'] = 0.0
        self._retry_due()

    def _wait_for_retry(self, item: dict[str, Any], exc: Exception, reason: str) -> bool:
        """Put a failed upload aside to be tried again; False when it is over."""
        if item['tries'] >= len(self.RETRY_DELAYS) or not worth_retry(exc) or not item['target'].is_file():
            return False
        with self._lock:
            delay = self.RETRY_DELAYS[item['tries']]
            item.update(tries=item['tries'] + 1, retry_at=time.time() + delay, error=reason)
            self._waiting.append(item)
            self._state.update({
                'status': 'failed', 'finished_at': int(time.time()),
                'error': f'{reason} — trying again in {max(1, round(delay / 60))} min',
            })
            self._arm_locked()
        return True

    def enqueue(
        self,
        rel_path: str,
        dest: str,
        *,
        remote_folder: str = '',
        include_subtitles: bool = True,
        delete_after_export: bool = False,
        also_delete: str = '',  # the video this one was made from: deleted with it
        picked: bool = False,  # remote_folder was chosen on Drive for this file: see _run_one
        flat: bool = False,  # straight into remote_folder, not into the file's own subfolder
        _again: dict[str, Any] | None = None,  # a saved upload that failed before
    ) -> dict[str, Any]:
        from . import pikpak as pikpak_mod
        dest = str(dest or '').strip().lower()
        if dest not in {'pikpak', 'gdrive', 'both'}:
            raise ValueError('Export destination must be pikpak, gdrive, or both')
        target = resolve_safe_path(self.root, rel_path, must_exist=True)
        if target.suffix.lower() not in (VIDEO_EXTENSIONS | SUBTITLE_EXTENSIONS | PHOTO_EXTENSIONS):
            raise ValueError('Only video, image or subtitle files can be exported')
        if dest in {'pikpak', 'both'} and not pikpak_mod.available():
            raise ValueError('PikPak CLI is not installed on this server')
        if dest in {'gdrive', 'both'} and not gdrive_available():
            raise ValueError(f'Google Drive rclone remote "{gdrive_remote()}:" is not configured')

        if dest in {'gdrive', 'both'}:
            drive_parts(remote_folder)
        # Pull & Run hands the picked folder down its steps as text: the ID shows where it is from.
        picked = picked or (str(remote_folder or '').startswith(('{', '//')) and is_picked(remote_folder))

        rel_norm = target.relative_to(self.root).as_posix()
        item = {
            'target': target,
            'rel_path': rel_norm,
            'dest': dest,
            'remote_folder': str(remote_folder or '').strip(),
            'include_subtitles': bool(include_subtitles),
            'delete_after_export': bool(delete_after_export),
            'also_delete': str(also_delete or ''),
            'picked': bool(picked),
            'flat': bool(flat),
            # Failed tries so far, when to try again, and what PikPak has: a repeat there makes a copy.
            'tries': 0, 'retry_at': 0.0, 'sent': [], 'error': '',
            **(_again or {}),
        }
        with self._lock:
            if item['retry_at'] > time.time():
                self._waiting.append(item)
                self._arm_locked()
                self._persist_locked()
                return self.snapshot()
            # Sent again by hand: that takes the place of the waiting try.
            for old in [i for i in self._waiting if all(i[k] == item[k] for k in ('rel_path', 'dest', 'remote_folder', 'flat'))]:
                self._waiting.remove(old)
                item['sent'] = old['sent']
            if self._state.get('status') == 'running' or self._paused or self._worker_busy_locked():
                self._queue.append(item)
                self._persist_locked()
                return self.snapshot()
            self._start_locked(item)
            self._persist_locked()
            return self.snapshot()

    def _start_locked(self, item: dict[str, Any]) -> None:
        self._cancelled.clear()
        self._current = item
        self._state = {
            'status': 'running',
            'path': item['rel_path'],
            'dest': item['dest'],
            'stage': 'queued',
            'percent': 0,
            'started_at': int(time.time()),
            'error': '',
        }
        self._thread = threading.Thread(
            target=self._worker,
            args=(item,),
            daemon=True,
            name='uav-web-export',
        )
        self._worker_thread = self._thread
        self._thread.start()

    def _worker(self, first_item: dict[str, Any]) -> None:
        current: dict[str, Any] | None = first_item
        while current is not None:
            try:
                self._run_one(current)
            except Exception as exc:  # never let the worker die with status 'running'
                ref = log_failure(_log, 'converter worker crashed', exc)
                with self._lock:
                    self._state['status'] = 'failed'
                    self._state['stage'] = 'failed'
                    self._state['error'] = f'Internal error ({type(exc).__name__}, ref {ref})'
            with self._lock:
                if self._finish_locked():
                    nxt = self._next_locked()
                    self._state = {
                        'status': 'running',
                        'path': nxt['rel_path'],
                        'dest': nxt['dest'],
                        'stage': 'queued',
                        'percent': 0,
                        'started_at': int(time.time()),
                        'error': '',
                    }
                    current = nxt
                else:
                    current = None
                    self._worker_thread = None  # decided to exit, under the lock
                self._persist_locked()
                if current is None or current['target'].suffix.lower() not in PHOTO_EXTENSIONS:
                    self._photos.flush()

    def _set_stage(self, stage: str, percent: int | None = None) -> None:
        with self._lock:
            self._state['stage'] = stage
            if percent is not None:
                self._state['percent'] = max(0, min(100, int(percent)))

    def _delete_intermediate(self, rel_path: str) -> None:
        """Delete the video the exported one was made from, with its subtitles, unless something needs it."""
        with self._lock:
            queued = any(i['rel_path'] == rel_path for i in self._queue + self._waiting)
        if queued or self.in_use(rel_path):
            return
        try:
            video = resolve_safe_path(self.root, rel_path, must_exist=True)
            shared = any(e != video and e.stem == video.stem and e.suffix.lower() in VIDEO_EXTENSIONS
                         for e in video.parent.iterdir())
            for fpath in [video] if shared else _collect_export_files(video, True):
                fpath.unlink(missing_ok=True)
        except (OSError, ValueError) as exc:
            log_failure(_log, 'Deleting the intermediate file after an export failed', exc, traceback=False)

    def _run_one(self, item: dict[str, Any]) -> None:
        target: Path = item['target']
        dest: str = item['dest']
        custom_folder: str = item['remote_folder']
        sub_dir = target.parent.relative_to(self.root).as_posix()
        sub_dir = '' if sub_dir == '.' else sub_dir
        folders = {}  # provider -> target folder
        for t in ('pikpak', 'gdrive'):
            # A folder picked on Drive says nothing about PikPak.
            base = default_cloud_folder(t) if t == 'pikpak' and item['picked'] else custom_folder or default_cloud_folder(t)
            if t == 'gdrive':  # the chosen folder as it is on Drive, local names made safe
                folders[t] = drive_join(base, *(() if item['flat'] else (sanitize_segment(p) for p in sub_dir.split('/') if p)))
            else:
                base = '/'.join(drive_parts(base)) if split_target(base)[0] else base
                folders[t] = f'{base}/{sub_dir}' if sub_dir else base

        files = _collect_export_files(target, item['include_subtitles'] and target.suffix.lower() in VIDEO_EXTENSIONS)
        targets = ['pikpak', 'gdrive'] if dest == 'both' else [dest]
        uploaded_to: list[str] = []
        photo = target.suffix.lower() in PHOTO_EXTENSIONS
        where = ', '.join(f"{'PikPak:/' if t == 'pikpak' else 'GDrive:'}{'/'.join(drive_parts(folders[t]))}"
                          for t in targets) if photo else ''
        def _set_proc(p: Any) -> None:
            with self._lock:
                self._active_proc = p

        try:
            total_ops = max(1, len(targets) * len(files))
            done_ops = 0
            for provider in targets:
                if self._cancelled.is_set():
                    raise ValueError('Cancelled by user')
                folder_path = folders[provider]
                if provider == 'pikpak':
                    self._set_stage(f'pikpak:{folder_path}', int((done_ops / total_ops) * 100))
                    parent_id = ensure_pikpak_folder(folder_path)
                    for fpath in files:
                        if self._cancelled.is_set():
                            raise ValueError('Cancelled by user')
                        self._set_stage(f'pikpak:{fpath.name}', int((done_ops / total_ops) * 100))
                        if fpath.name not in item['sent']:
                            _upload_file_to_pikpak(fpath, parent_id, on_proc=_set_proc)
                            item['sent'] = [*item['sent'], fpath.name]
                        done_ops += 1
                    uploaded_to.append(f'PikPak:/{folder_path}')
                elif provider == 'gdrive':
                    for fpath in files:
                        if self._cancelled.is_set():
                            raise ValueError('Cancelled by user')
                        base_pct = int((done_ops / total_ops) * 100)
                        span_pct = max(1, int(100 / total_ops))
                        self._set_stage(f'gdrive:{fpath.name}', base_pct)
                        # A chosen folder may hold unrelated files, so no video there is replaced.
                        # Subtitles are: sending a corrected one again is what they are sent for.
                        keep = photo or (bool(custom_folder) and fpath.suffix.lower() in VIDEO_EXTENSIONS)
                        try:
                            _upload_file_to_gdrive(
                                fpath,
                                folder_path,
                                on_pct=lambda p, b=base_pct, s=span_pct: self._set_stage(
                                    f'gdrive:{fpath.name}', b + int((p / 100.0) * s),
                                ),
                                on_proc=_set_proc,
                                **({'keep_existing': True} if keep else {}),
                            )
                        except DriveFileExists:
                            # The same video under another date is there already: go on with its subtitles.
                            if photo or item['delete_after_export'] or not on_drive(folder_path, fpath.name, fpath.stat().st_size):
                                raise
                        done_ops += 1
                    uploaded_to.append('GDrive:' + '/'.join(drive_parts(folder_path)))
                    self.on_uploaded(drive_join(folder_path, target.name))
            cleaned = False
            size = target.stat().st_size if target.is_file() else 0
            kept = bool(item.get('delete_after_export')) and self.in_use(item['rel_path'])
            if item.get('delete_after_export') and not kept:
                video_path = files[0]
                # Another video with the same stem (x.mkv beside x.mp4) still
                # uses these files: only remove the exported video then.
                shared = any(
                    e != video_path and e.stem == video_path.stem and e.is_file()
                    and e.suffix.lower() in VIDEO_EXTENSIONS
                    for e in video_path.parent.iterdir()
                ) if video_path.parent.is_dir() else False
                # Subtitle job notes are of no use on the cloud or without the video.
                notes = [
                    video_path.with_name(name) for name in (
                        f'.{video_path.stem}.uav_subtitles.json',
                        f'{video_path.stem}.uav_subtitles.json',
                        f'.{video_path.stem}.jable_subtitles.json',
                    )
                ] if item['include_subtitles'] else []
                for fpath in (files[:1] if shared else files + notes):
                    try:
                        if fpath.is_file():
                            fpath.unlink()
                            cleaned = True
                    except OSError:
                        pass
                if item['also_delete']:
                    self._delete_intermediate(item['also_delete'])
            with self._lock:
                self._state.update({
                    'status': 'completed',
                    'stage': 'done',
                    'percent': 100,
                    'uploaded_to': uploaded_to,
                    'file_count': len(files),
                    'deleted_local': cleaned,
                    'kept_in_use': kept,
                    'finished_at': int(time.time()),
                })
            if photo:
                self._photos.sent(where, target.name, size)
                return
            if self._notifier:
                self._notifier.notify(
                    'completed',
                    f'Cloud Export completed ({", ".join(uploaded_to)})',
                    item['rel_path'] + (' (local file cleaned)' if cleaned else '')
                    + (' (local file kept: another task uses it)' if kept else ''),
                )
            if self._history:
                self._history.record(
                    'export', 'completed', item['rel_path'],
                    detail=', '.join(uploaded_to) + (' (local cleaned)' if cleaned else '')
                    + (' (local kept: another task uses it)' if kept else ''),
                    size=size,
                )
        except Exception as exc:
            if self._stopping():
                return
            cancelled = self._cancelled.is_set()
            if not cancelled and not photo and self._wait_for_retry(item, exc, public_error(exc, 'Cloud export failed')):
                log_failure(_log, 'Cloud Export failed, trying again later', exc, traceback=False)
                return
            with self._lock:
                self._state.update({
                    'status': 'cancelled' if cancelled else 'failed',
                    'error': 'Cancelled by user' if cancelled else public_error(exc, 'Cloud export failed'),
                    'finished_at': int(time.time()),
                })
            if not cancelled:
                log_failure(_log, 'Cloud Export failed', exc, traceback=False)
            if photo:
                if cancelled:
                    self._photos.cancelled(where, target.name)
                else:
                    self._photos.failed(where, target.name, public_error(exc, type(exc).__name__))
                return
            if self._notifier and not cancelled:
                self._notifier.notify('failed', 'Cloud Export failed', f"{item['rel_path']}: {public_error(exc, type(exc).__name__)}")
            if self._history:
                self._history.record(
                    'export', 'cancelled' if cancelled else 'failed', item['rel_path'],
                    detail='Cancelled by user' if cancelled else public_error(exc, type(exc).__name__, limit=200),
                )


class ConvertRunner(ResumableRunner):
    """Single-worker queued FFmpeg converter (MKV/AVI/WMV -> MP4) with pipeline chaining."""

    KIND = 'convert'

    def __init__(self, root: Path, *, enhance_runner=None, subtitle_runner=None, export_runner: CloudExportRunner | None = None, notifier=None, history=None, heavy_lock: threading.Lock | None = None, task_store=None):
        self.root = Path(root).resolve()
        self._enhance_runner = enhance_runner
        self._subtitle_runner = subtitle_runner
        self._export_runner = export_runner
        self._notifier = notifier
        self._history = history
        self._heavy_lock = heavy_lock
        self._init_resume(task_store)
        self._lock = threading.RLock()
        self._state: dict[str, Any] = {'status': 'idle', 'queued': 0}
        self._queue: list[dict[str, Any]] = []
        self._thread: threading.Thread | None = None
        self._cancelled = threading.Event()
        self._active_proc: Any = None

    _SAVED = ('preset', 'delete_source', 'then_enhance', 'then_subtitle', 'export_dest', 'export_folder',
              'delete_after_export', 'delete_source_after_export', 'font_size', 'start_time', 'end_time')

    def _save_item(self, item: dict[str, Any]) -> dict[str, Any]:
        sub = item['sub_path']
        return {'path': item['rel_path'], 'sub_path': sub.relative_to(self.root).as_posix() if sub else '',
                **{key: item[key] for key in self._SAVED}}

    def _restore_item(self, saved: dict[str, Any]) -> None:
        self.enqueue(saved['path'], sub_path=saved['sub_path'], **{key: saved[key] for key in self._SAVED if key in saved})

    def restore(self) -> None:
        # Nothing converts yet, so temp files beside the interrupted video are leftovers.
        saved = self._task_store.snapshot().get(self.KIND, []) if self._task_store is not None else []
        for job in saved[:1]:
            try:
                folder = resolve_safe_path(self.root, str(job.get('path') or ''), must_exist=True).parent
                for left in folder.glob('.conv_*'):
                    if left.is_file() and not left.is_symlink():
                        left.unlink()
            except (OSError, ValueError):
                pass
        super().restore()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            snap = dict(self._state)
            snap['queued'] = len(self._queue)
            return snap

    def cancel(self) -> dict[str, Any]:
        with self._lock:
            self._queue.clear()
            self._cancelled.set()
            self._current = None  # a cancelled task must not come back after a restart
            self._persist_locked()
            if self._state.get('status') == 'running':
                self._state['stage'] = 'cancelling'
            proc = self._active_proc
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
        return self.snapshot()

    def enqueue(
        self,
        rel_path: str,
        preset: str = 'mp4_smart',
        *,
        delete_source: bool = False,
        then_enhance: str = 'none',
        then_subtitle: str = 'none',
        export_dest: str = 'none',
        export_folder: str = '',
        delete_after_export: bool = False,
        delete_source_after_export: bool = False,  # only for a plain convert -> export
        sub_path: str = '',
        font_size: int = 22,
        start_time: Any = None,
        end_time: Any = None,
    ) -> dict[str, Any]:
        if preset not in CONVERT_PRESETS:
            raise ValueError(f'Unsupported convert preset: {preset}')
        then_enhance_clean = str(then_enhance or 'none').strip()
        if then_enhance_clean != 'none':
            from .enhance import ENHANCE_PRESETS
            if then_enhance_clean == 'remove_watermark' or then_enhance_clean not in ENHANCE_PRESETS:
                raise ValueError(f'Unsupported enhance preset: {then_enhance_clean}')
        export_dest = str(export_dest or 'none').strip().lower()
        if export_dest not in _EXPORT_DESTS:
            raise ValueError('Unsupported export destination')
        if shutil.which('ffmpeg') is None:
            raise ValueError('ffmpeg is not installed on this server')
        video = resolve_safe_path(self.root, rel_path, must_exist=True)
        if video.suffix.lower() not in VIDEO_EXTENSIONS:
            raise ValueError('Only video files can be converted')
        rel_norm = video.relative_to(self.root).as_posix()

        resolved_sub: Path | None = None
        if preset in {'mux_softsub', 'burn_hardsub'}:
            explicit_sub = resolve_safe_path(self.root, sub_path, must_exist=True) if sub_path else None
            resolved_sub = _pick_subtitle_for_video(video, explicit_sub)

        trim_start: float | None = None
        trim_end: float | None = None
        if preset == 'trim_lossless':
            from .enhance import parse_timestamp_seconds
            trim_start = parse_timestamp_seconds(start_time) if str(start_time or '').strip() else 0.0
            trim_end = parse_timestamp_seconds(end_time) if str(end_time or '').strip() else None
            if trim_end is not None and trim_end <= trim_start:
                raise ValueError('End time must be greater than start time')
            if trim_start == 0.0 and trim_end is None:
                raise ValueError('Specify a start time and/or end time to trim')

        item = {
            'video': video,
            'rel_path': rel_norm,
            'preset': preset,
            'delete_source': bool(delete_source),
            'then_enhance': str(then_enhance or 'none').strip(),
            'then_subtitle': str(then_subtitle or 'none').strip(),
            'export_dest': export_dest,
            'export_folder': str(export_folder or '').strip(),
            'delete_after_export': bool(delete_after_export),
            'delete_source_after_export': bool(delete_source_after_export),
            'sub_path': resolved_sub,
            'font_size': max(14, min(44, int(font_size or 22))),
            'start_time': trim_start,
            'end_time': trim_end,
        }
        with self._lock:
            if self._state.get('status') == 'running' or self._paused or self._worker_busy_locked():
                self._queue.append(item)
                self._persist_locked()
                return self.snapshot()
            self._start_locked(item)
            self._persist_locked()
            return self.snapshot()

    def _start_locked(self, item: dict[str, Any]) -> None:
        self._cancelled.clear()
        self._current = item
        self._state = {
            'status': 'running',
            'path': item['rel_path'],
            'preset': item['preset'],
            'stage': 'probing',
            'percent': 0,
            'started_at': int(time.time()),
            'error': '',
        }
        self._thread = threading.Thread(
            target=self._worker,
            args=(item,),
            daemon=True,
            name='uav-web-convert',
        )
        self._worker_thread = self._thread
        self._thread.start()

    def _worker(self, first_item: dict[str, Any]) -> None:
        current: dict[str, Any] | None = first_item
        while current is not None:
            try:
                self._run_one(current)
            except Exception as exc:  # never let the worker die with status 'running'
                ref = log_failure(_log, 'converter worker crashed', exc)
                with self._lock:
                    self._state['status'] = 'failed'
                    self._state['stage'] = 'failed'
                    self._state['error'] = f'Internal error ({type(exc).__name__}, ref {ref})'
                self._report_crash('Convert', current['rel_path'], current['preset'], self._state['error'])
            with self._lock:
                if self._finish_locked():
                    nxt = self._next_locked()
                    self._state = {
                        'status': 'running',
                        'path': nxt['rel_path'],
                        'preset': nxt['preset'],
                        'stage': 'probing',
                        'percent': 0,
                        'started_at': int(time.time()),
                        'error': '',
                    }
                    current = nxt
                else:
                    current = None
                    self._worker_thread = None  # decided to exit, under the lock
                self._persist_locked()

    def _run_one(self, item: dict[str, Any]) -> None:
        video: Path = item['video']
        preset: str = item['preset']
        spec = CONVERT_PRESETS[preset]
        ext = str(spec['ext'])
        if preset == 'mux_softsub':
            suffix_tag = '.softsub'
        elif preset == 'burn_hardsub':
            suffix_tag = '.hardsub'
        elif preset == 'trim_lossless':
            suffix_tag = '.trim'
        else:
            suffix_tag = '.converted'
        if preset in {'mux_softsub', 'burn_hardsub', 'trim_lossless'}:
            out_path = output_path(video, suffix_tag, ext)
        else:
            out_path = video.parent / (fit_stem(video.stem, len(ext)) + ext)
            if out_path == video or out_path.exists():
                out_path = output_path(video, suffix_tag, ext)

        fd, tmp_name = tempfile.mkstemp(prefix='.conv_', suffix=ext, dir=str(video.parent))
        os.close(fd)
        tmp_path = Path(tmp_name)
        tmp_sub_path: Path | None = None
        err_file = tempfile.TemporaryFile(mode='w+b')
        heavy_acquired = False
        try:
            info = probe_streams(video)
            duration_us = max(0.0, float(info.get('duration_s') or 0.0) * 1_000_000.0)
            sub_for_argv: Path | None = item.get('sub_path')
            if preset == 'burn_hardsub' and sub_for_argv is not None:
                sfd, sname = tempfile.mkstemp(prefix='uav_burn_', suffix='.srt')
                os.close(sfd)
                tmp_sub_path = Path(sname)
                shutil.copyfile(sub_for_argv, tmp_sub_path)
                sub_for_argv = tmp_sub_path
            argv, strategy = build_convert_argv(
                video, tmp_path, preset, info,
                sub_path=sub_for_argv,
                font_size=int(item.get('font_size') or 22),
                start_time=item.get('start_time'),
                end_time=item.get('end_time'),
            )
            if strategy in {
                'smart_transcode_h264', 'transcode_h264', 'transcode_h264_1080p',
                'transcode_hevc', 'burn_hardsub', 'mux_softsub_transcode',
            }:
                from .metrics import acquire_heavy_lock
                def _on_wait() -> None:
                    with self._lock:
                        self._state['stage'] = 'waiting_resource'
                        self._state['percent'] = 0
                if not acquire_heavy_lock(self._heavy_lock, self._cancelled, _on_wait):
                    raise ValueError('Cancelled by user')
                heavy_acquired = True
            with self._lock:
                self._state['stage'] = strategy
                self._state['percent'] = 1

            proc = subprocess.Popen(
                argv,
                stdout=subprocess.PIPE,
                stderr=err_file,
                stdin=subprocess.DEVNULL,
                text=True,
                errors='replace',
            )
            with self._lock:
                self._active_proc = proc
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if self._cancelled.is_set():
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    break
                line = raw_line.strip()
                if duration_us > 0:
                    m = _OUT_TIME_US_RE.match(line)
                    if m:
                        pct = min(99, max(1, int((float(m.group(1)) / duration_us) * 100)))
                        with self._lock:
                            self._state['percent'] = pct
            proc.wait()
            with self._lock:
                self._active_proc = None
            if self._cancelled.is_set():
                raise ValueError('Cancelled by user')
            if proc.returncode != 0 or not tmp_path.is_file() or tmp_path.stat().st_size == 0:
                err_file.seek(0)
                err = err_file.read(32768).decode('utf-8', 'replace').strip()
                last = err.splitlines()[-1] if err else f'exit code {proc.returncode}'
                raise ValueError(f'Convert failed: {last[:220]}')

            os.replace(tmp_path, out_path)
            _copy_sidecars(video, out_path)
            if item['delete_source'] and video != out_path and video.is_file():
                try:
                    video.unlink()
                except OSError:
                    pass

            rel_out = out_path.relative_to(self.root).as_posix()
            with self._lock:
                self._state.update({
                    'status': 'completed',
                    'stage': strategy,
                    'percent': 100,
                    'output': rel_out,
                    'finished_at': int(time.time()),
                })

            then_sub = item['then_subtitle']
            then_enh = item['then_enhance']
            export_dest = item['export_dest']
            export_folder = item['export_folder']

            del_after = bool(item.get('delete_after_export', False))
            if self._notifier and then_enh == 'none' and export_dest == 'none':
                self._notifier.notify('completed', f'Convert ({preset}) completed', rel_out)
            if self._history:
                out_sz = out_path.stat().st_size if out_path.is_file() else 0
                self._history.record('convert', 'completed', rel_out, detail=f'{preset} ({strategy})', size=out_sz)

            export_now = True
            if then_sub and then_sub != 'none' and self._subtitle_runner is not None:
                on_done = None
                if (not then_enh or then_enh == 'none') and export_dest != 'none' and self._export_runner is not None:
                    on_done = ExportStep(self._export_runner, export_dest, export_folder, del_after, rel_out)
                try:
                    self._subtitle_runner.start(rel_out, then_sub, on_done=on_done)
                    export_now = on_done is None
                except Exception:
                    pass

            if then_enh and then_enh != 'none' and self._enhance_runner is not None:
                cb = None
                if export_dest != 'none' and self._export_runner is not None:
                    cb = ExportStep(self._export_runner, export_dest, export_folder, del_after)
                try:
                    self._enhance_runner.enqueue(rel_out, then_enh, preview=False, on_complete=cb)
                except Exception:
                    pass
            elif export_now and export_dest != 'none' and self._export_runner is not None:
                try:
                    self._export_runner.enqueue(
                        rel_out, export_dest, remote_folder=export_folder,
                        include_subtitles=True, delete_after_export=del_after,
                        **({'also_delete': item['rel_path']} if item['delete_source_after_export'] else {}),
                    )
                except Exception:
                    pass
        except Exception as exc:
            if self._stopping():
                return
            cancelled = self._cancelled.is_set()
            with self._lock:
                self._active_proc = None
                self._state.update({
                    'status': 'cancelled' if cancelled else 'failed',
                    'error': 'Cancelled by user' if cancelled else public_error(exc, 'Convert failed'),
                    'finished_at': int(time.time()),
                })
            if not cancelled:
                log_failure(_log, f'Convert ({preset}) failed', exc, traceback=False)
            if self._notifier and not cancelled:
                self._notifier.notify('failed', f'Convert ({preset}) failed', f"{item['rel_path']}: {public_error(exc, type(exc).__name__)}")
            if self._history:
                self._history.record(
                    'convert', 'cancelled' if cancelled else 'failed', item['rel_path'],
                    detail='Cancelled by user' if cancelled else public_error(exc, type(exc).__name__, limit=200),
                )
        finally:
            if heavy_acquired and self._heavy_lock is not None:
                try:
                    self._heavy_lock.release()
                except RuntimeError:
                    pass
            if tmp_sub_path is not None and tmp_sub_path.exists():
                try:
                    tmp_sub_path.unlink()
                except OSError:
                    pass
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            try:
                err_file.close()
            except OSError:
                pass
