"""Background De-mosaic (Lada) and AI Video Upscale (Real-ESRGAN + GFPGAN + OpenVINO).

Reuses the VPS-installed Lada wrapper (`/home/deploy/lada/lada-run`) and
Convertor's OpenVINO upscaler & face restorer (`/home/deploy/convertor/.venv/bin/python`)
without duplicating heavy ML dependencies inside UAV Downloader's venv.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any

from .library import SUBTITLE_EXTENSIONS, VIDEO_EXTENSIONS, fit_stem, output_path, resolve_safe_path
from .errors import get_logger, log_failure, public_error
from .metrics import require_space
from .runner_pause import ExportStep, MuxStep, ResumableRunner

_log = get_logger('web.enhance')

_PERCENT_RE = re.compile(r'(\d{1,3})%\|')
_PROGRESS_KV_RE = re.compile(r'progress=([0-9]*\.?[0-9]+)')

ENHANCE_PRESETS = {
    'upscale_cinema_1080p': {
        'label': 'AI Upscale: Cinema 1080p (+Face & Grain)',
        'suffix': '.cinema-1080p',
        'kind': 'upscale_cinema',
        'model': 'realesr-general-x4v3.pth',
        'target_height': 1080,
        'face_restore': True,
        'pre_denoise': True,
        'texture_blend': True,
    },
    'upscale_cinema_4k': {
        'label': 'AI Upscale: Cinema 4K (+Face & Grain)',
        'suffix': '.cinema-4k',
        'kind': 'upscale_cinema',
        'model': 'realesr-general-x4v3.pth',
        'target_height': 2160,
        'face_restore': True,
        'pre_denoise': True,
        'texture_blend': True,
    },
    'upscale_face_2x': {
        'label': 'AI Upscale 2x + Face Restore (GFPGAN)',
        'suffix': '.upscale2x-face',
        'kind': 'upscale_cinema',
        'model': 'realesr-general-x4v3.pth',
        'scale': 2.0,
        'face_restore': True,
        'pre_denoise': True,
        'texture_blend': True,
    },
    'upscale_general_2x': {
        'label': 'AI Upscale 2x (General / Real)',
        'suffix': '.upscale2x',
        'kind': 'upscale_cinema',
        'model': 'realesr-general-x4v3.pth',
        'scale': 2.0,
        'face_restore': False,
        'pre_denoise': True,
        'texture_blend': True,
    },
    'upscale_anime_2x': {
        'label': 'AI Upscale 2x (Fast)',
        'suffix': '.upscale2x-fast',
        'kind': 'upscale',
        'model': 'realesr-animevideov3.pth',
        'scale': 2.0,
    },
    'upscale_general_4x': {
        'label': 'AI Upscale 4x (General / Real)',
        'suffix': '.upscale4x',
        'kind': 'upscale_cinema',
        'model': 'realesr-general-x4v3.pth',
        'scale': 4.0,
        'face_restore': False,
        'pre_denoise': True,
        'texture_blend': True,
    },
    'demosaic_hq': {
        'label': 'De-mosaic: Realistic HQ (v4-accurate + Grain)',
        'suffix': '.demosaic-hq',
        'kind': 'demosaic_hq',
    },
    'demosaic_ultra': {
        'label': 'De-mosaic: Ultra Stable (v4-accurate + Clip 300 + CRF 17)',
        'suffix': '.demosaic-ultra',
        'kind': 'demosaic_ultra',
    },
    'demosaic_fast': {
        'label': 'De-mosaic: Fast (v4-fast)',
        'suffix': '.demosaic-fast',
        'kind': 'demosaic_fast',
    },
    'demosaic_upscale2x': {
        'label': 'De-mosaic HQ + Upscale 2x (+Face)',
        'suffix': '.demosaic-2x',
        'kind': 'demosaic_upscale2x',
    },
    'remove_watermark': {
        'label': 'Remove Watermark / Text (Selected Zones)',
        'suffix': '.clean',
        'kind': 'remove_watermark',
    },
}

DELOGO_MODES = frozenset({'delogo', 'blur', 'solid'})

TEXTURE_LEVELS: dict[str, tuple[float, int]] = {
    'off': (0.0, 0),
    'subtle': (0.25, 3),
    'medium': (0.35, 4),
    'crisp': (0.48, 5),
}


def parse_timestamp_seconds(value: Any) -> float:
    """Parse ``SS``, ``MM:SS``, or ``HH:MM:SS`` into non-negative seconds."""
    if value is None or value == '':
        return 0.0
    if isinstance(value, (int, float)):
        if isinstance(value, bool) or not math.isfinite(value) or value < 0:
            raise ValueError('Invalid start time')
        return float(value)
    text = str(value).strip()
    if not text:
        return 0.0
    parts = text.split(':')
    if len(parts) > 3:
        raise ValueError('Invalid timestamp format (use SS, MM:SS, or HH:MM:SS)')
    try:
        nums = [float(p) for p in parts]
    except ValueError as exc:
        raise ValueError('Invalid timestamp format (use SS, MM:SS, or HH:MM:SS)') from exc
    if any(n < 0 or not math.isfinite(n) for n in nums):
        raise ValueError('Invalid timestamp')
    if len(nums) == 1:
        return nums[0]
    if len(nums) == 2:
        return nums[0] * 60.0 + nums[1]
    return nums[0] * 3600.0 + nums[1] * 60.0 + nums[2]


def _fmt_eta_short(seconds: float) -> str:
    sec = max(0, int(seconds))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f'{h}h {m:02d}m'
    if m:
        return f'{m}m {s:02d}s'
    return f'{s}s'


def parse_segments_spec(raw: Any, total_duration: float = 0.0) -> list[tuple[float, float]]:
    """Parse comma/semicolon-separated ``start-end`` ranges (e.g. ``12:00-25:00, 48:00-1:05:00``)."""
    text = str(raw or '').strip()
    if not text:
        return []
    ranges: list[tuple[float, float]] = []
    for part in re.split(r'[,;]+', text):
        token = part.strip()
        if not token:
            continue
        if '-' not in token:
            raise ValueError(f'Invalid segment range "{token}" (use start-end, e.g. 12:00-25:00)')
        left, right = token.split('-', 1)
        start_s = parse_timestamp_seconds(left)
        end_s = parse_timestamp_seconds(right)
        if total_duration > 0:
            end_s = min(end_s, total_duration)
        if end_s <= start_s:
            raise ValueError(f'Segment end must be after start: "{token}"')
        ranges.append((start_s, end_s))
    if not ranges:
        return []
    ranges.sort(key=lambda r: r[0])
    merged: list[tuple[float, float]] = [ranges[0]]
    for s, e in ranges[1:]:
        ps, pe = merged[-1]
        if s <= pe + 0.5:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def build_timeline_plan(
    total_duration: float,
    restore_ranges: list[tuple[float, float]],
    chunk_seconds: int = 0,
) -> list[dict[str, Any]]:
    """Build ordered copy/restore chunks covering the video for multi-segment & checkpointing."""
    dur = max(0.0, float(total_duration))
    if dur <= 0.0:
        if restore_ranges:
            dur = max(e for _, e in restore_ranges)
        else:
            return []

    def _split_restore(s: float, e: float) -> list[dict[str, Any]]:
        if chunk_seconds <= 0 or (e - s) <= chunk_seconds + 15:
            return [{'action': 'restore', 'start': s, 'end': e}]
        out: list[dict[str, Any]] = []
        cur = s
        while cur < e - 0.25:
            nxt = min(e, cur + chunk_seconds)
            if e - nxt < 15:
                nxt = e
            out.append({'action': 'restore', 'start': cur, 'end': nxt})
            cur = nxt
        return out

    if not restore_ranges:
        return _split_restore(0.0, dur)

    plan: list[dict[str, Any]] = []
    cursor = 0.0
    for s, e in restore_ranges:
        s_c = max(0.0, min(dur, s))
        e_c = max(s_c, min(dur, e))
        if s_c - cursor >= 0.25:
            plan.append({'action': 'copy', 'start': cursor, 'end': s_c})
        if e_c - s_c >= 0.25:
            plan.extend(_split_restore(s_c, e_c))
        cursor = max(cursor, e_c)
    if dur - cursor >= 0.25:
        plan.append({'action': 'copy', 'start': cursor, 'end': dur})
    return plan


def probe_video_duration(path: Path) -> float:
    """Return video duration in seconds via ffprobe, or 0.0 on failure."""
    ffprobe = shutil.which('ffprobe')
    if not ffprobe:
        return 0.0
    try:
        proc = subprocess.run(
            [
                ffprobe, '-v', 'error',
                '-show_entries', 'format=duration',
                '-of', 'default=noprint_wrappers=1:nokey=1',
                str(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=10,
        )
        val = float((proc.stdout or '').strip() or 0.0)
        return val if val > 0 else 0.0
    except Exception:
        return 0.0


def build_demosaic_preprocess_argv(
    src: Path,
    dst: Path,
    *,
    deinterlace: bool = False,
    cap_30fps: bool = False,
    start_seconds: float = 0.0,
    duration: float = 0.0,
) -> list[str]:
    """Optional Deinterlace (bwdif) + 60->30 FPS + accurate clip cut before Lada."""
    ffmpeg = shutil.which('ffmpeg') or 'ffmpeg'
    argv = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error']
    if start_seconds > 0:
        argv += ['-ss', f'{start_seconds:.3f}']
    argv += ['-i', str(src)]
    if duration > 0:
        argv += ['-t', f'{duration:.3f}']
    vf: list[str] = []
    if deinterlace:
        vf.append('bwdif=mode=send_frame:parity=auto:deint=interlaced')
    if cap_30fps:
        vf.append('fps=30')
    if vf:
        argv += ['-vf', ','.join(vf)]
    argv += [
        '-c:v', 'libx264', '-crf', '16', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-b:a', '192k',
        str(dst),
    ]
    return argv


def build_concat_argv(
    chunk_files: list[Path],
    list_file: Path,
    dst: Path,
    *,
    cas: float = 0.0,
    grain: int = 0,
) -> list[str]:
    """Concatenate processed/copied chunks into one MP4 with optional final CAS+grain."""
    lines = []
    for cf in chunk_files:
        escaped = str(cf).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    list_file.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    ffmpeg = shutil.which('ffmpeg') or 'ffmpeg'
    argv = [
        ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
        '-f', 'concat', '-safe', '0', '-i', str(list_file),
    ]
    if cas > 0 or grain > 0:
        argv += [
            '-vf', f'cas={cas:.2f},noise=alls={int(grain)}:allf=t+u',
            '-c:v', 'libx264', '-crf', '18', '-preset', 'medium', '-pix_fmt', 'yuv420p',
            '-c:a', 'aac', '-b:a', '192k',
        ]
    else:
        argv += ['-c', 'copy']
    argv += ['-movflags', '+faststart', str(dst)]
    return argv


def lada_bin() -> str | None:
    env = os.environ.get('UAV_DEMOSAIC_BIN', '').strip()
    if env and Path(env).is_file():
        return env
    default = Path('/home/deploy/lada/lada-run')
    if default.is_file():
        return str(default)
    return shutil.which('lada-cli')


def lada_weights_dir() -> Path:
    env = os.environ.get('LADA_MODEL_WEIGHTS_DIR', '').strip()
    return Path(env) if env else Path('/home/deploy/lada/model_weights')


def convertor_root() -> Path:
    env = os.environ.get('UAV_CONVERTOR_ROOT', '').strip()
    return Path(env) if env else Path('/home/deploy/convertor')


def convertor_models_dir() -> Path:
    env = os.environ.get('UAV_CONVERTOR_MODELS', '').strip()
    return Path(env) if env else Path('/home/deploy/.convertor/models')


def upscale_python() -> str | None:
    py = convertor_root() / '.venv' / 'bin' / 'python'
    return str(py) if py.is_file() else None


def face_restore_paths() -> tuple[Path, Path] | None:
    mdir = convertor_models_dir()
    model = mdir / 'GFPGANv1.4.pth'
    detector = mdir / 'face' / 'yunet.onnx'
    if model.is_file() and detector.is_file():
        return model, detector
    return None


def capabilities() -> dict[str, Any]:
    wdir = lada_weights_dir()
    mdir = convertor_models_dir()
    return {
        'demosaic_available': lada_bin() is not None,
        'has_v4_accurate': (wdir / 'lada_mosaic_detection_model_v4_accurate.pt').is_file(),
        'has_v1_2_full': (wdir / 'lada_mosaic_restoration_model_generic_v1.2_full.pth').is_file(),
        'upscale_available': upscale_python() is not None and mdir.is_dir(),
        'face_restore_available': upscale_python() is not None and face_restore_paths() is not None,
        'ffmpeg_available': shutil.which('ffmpeg') is not None,
    }


def normalize_delogo_boxes(raw_boxes: Any) -> list[dict[str, float]]:
    """Validate and normalize 1..8 watermark removal boxes in [0..1] coords."""
    import math
    if not isinstance(raw_boxes, list) or not (1 <= len(raw_boxes) <= 8):
        raise ValueError('Select between 1 and 8 watermark zones')
    cleaned: list[dict[str, float]] = []
    for item in raw_boxes:
        if not isinstance(item, dict):
            raise ValueError('Invalid watermark box')
        raw_vals = [item.get('x', -1), item.get('y', -1), item.get('w', 0), item.get('h', 0)]
        if any(isinstance(v, bool) for v in raw_vals):
            raise ValueError('Watermark coordinates must be numeric')
        try:
            x, y, w, h = (float(v) for v in raw_vals)
        except (TypeError, ValueError) as exc:
            raise ValueError('Watermark coordinates must be numeric') from exc
        if not all(math.isfinite(v) for v in (x, y, w, h)):
            raise ValueError('Watermark coordinates must be finite')
        x = max(0.0, min(0.995, x))
        y = max(0.0, min(0.995, y))
        w = min(w, 1.0 - x)
        h = min(h, 1.0 - y)
        if w < 0.005 or h < 0.005:
            raise ValueError('Watermark zone is too small; drag a larger box')
        cleaned.append({'x': round(x, 5), 'y': round(y, 5), 'w': round(w, 5), 'h': round(h, 5)})
    return cleaned


def extract_frame_jpeg(video_path: Path, timestamp_sec: float = 10.0) -> tuple[bytes, dict[str, Any]]:
    """Extract a single JPEG preview frame at timestamp_sec for interactive box selection."""
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise ValueError('ffmpeg is not installed on this server')
    width, height, _ = probe_video_metrics(video_path)
    duration = probe_video_duration(video_path)
    seek_s = max(0.0, float(timestamp_sec or 0.0))
    if duration > 1.0:
        seek_s = min(seek_s, max(0.0, duration - 0.5))
    argv = [
        ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error',
        '-ss', f'{seek_s:.3f}',
        '-i', str(video_path),
        '-frames:v', '1',
        '-vf', "scale='min(1280,iw)':-2",
        '-q:v', '3',
        '-f', 'image2pipe',
        '-vcodec', 'mjpeg',
        'pipe:1',
    ]
    proc = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
    if proc.returncode != 0 or not proc.stdout:
        # Fallback to t=0 if seek landed past keyframe/end
        argv[5] = '0.000'
        seek_s = 0.0
        proc = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        if proc.returncode != 0 or not proc.stdout:
            err = (proc.stderr or b'').decode('utf-8', errors='replace')[:200]
            raise ValueError(f'Could not extract video frame: {err or "ffmpeg error"}')
    return proc.stdout, {
        'width': width,
        'height': height,
        'duration': round(duration, 2),
        'time': round(seek_s, 2),
    }


def _boxes_to_pixels(boxes: list[dict[str, float]], width: int, height: int) -> list[tuple[int, int, int, int]]:
    """Convert normalized [0..1] boxes to safe FFmpeg pixel rects strictly inside frame."""
    vw = max(16, int(width))
    vh = max(16, int(height))
    rects: list[tuple[int, int, int, int]] = []
    for box in boxes:
        px = int(round(box['x'] * vw))
        py = int(round(box['y'] * vh))
        pw = int(round(box['w'] * vw))
        ph = int(round(box['h'] * vh))
        # FFmpeg delogo requires x >= 1, y >= 1, x + w <= vw - 1, y + h <= vh - 1
        px = max(1, min(vw - 3, px))
        py = max(1, min(vh - 3, py))
        pw = max(2, min(vw - 1 - px, pw))
        ph = max(2, min(vh - 1 - py, ph))
        rects.append((px, py, pw, ph))
    return rects


def build_watermark_remove_argv(
    input_path: Path,
    output_path: Path,
    *,
    width: int,
    height: int,
    boxes: list[dict[str, float]],
    mode: str = 'delogo',
    fast_start: bool = True,
) -> list[str]:
    """Build FFmpeg argv to remove/blur/cover watermark or text zones."""
    ffmpeg = shutil.which('ffmpeg') or 'ffmpeg'
    clean_mode = str(mode or 'delogo').strip().lower()
    if clean_mode not in DELOGO_MODES:
        raise ValueError('Unsupported watermark removal mode')
    vw = max(16, int(width))
    vh = max(16, int(height))
    norm_vf = f'scale={vw}:{vh}:force_original_aspect_ratio=decrease,pad={vw}:{vh}:(ow-iw)/2:(oh-ih)/2,setsar=1'
    rects = _boxes_to_pixels(boxes, vw, vh)
    argv = [
        ffmpeg, '-y', '-nostdin', '-hide_banner', '-loglevel', 'error',
        '-progress', 'pipe:1', '-nostats',
        '-i', str(input_path),
    ]
    if clean_mode == 'delogo':
        vf = norm_vf + ',' + ','.join(f'delogo=x={x}:y={y}:w={w}:h={h}:show=0' for x, y, w, h in rects)
        argv += ['-vf', vf, '-map', '0:v:0', '-map', '0:a?']
    elif clean_mode == 'solid':
        vf = norm_vf + ',' + ','.join(f'drawbox=x={x}:y={y}:w={w}:h={h}:color=black@0.95:t=fill' for x, y, w, h in rects)
        argv += ['-vf', vf, '-map', '0:v:0', '-map', '0:a?']
    else:
        # Soft gaussian blur per selected zone via filter_complex
        fc_parts: list[str] = [f'[0:v]{norm_vf}[normv]']
        cur = 'normv'
        for idx, (x, y, w, h) in enumerate(rects):
            b_lbl = f'base{idx}'
            s_lbl = f'src{idx}'
            bl_lbl = f'bl{idx}'
            out_lbl = f'v{idx}'
            sigma = max(2, min(18, min(w, h) // 3))
            fc_parts.append(f'[{cur}]split=2[{b_lbl}][{s_lbl}]')
            fc_parts.append(f'[{s_lbl}]crop={w}:{h}:{x}:{y},gblur=sigma={sigma}[{bl_lbl}]')
            fc_parts.append(f'[{b_lbl}][{bl_lbl}]overlay={x}:{y}[{out_lbl}]')
            cur = out_lbl
        argv += ['-filter_complex', ';'.join(fc_parts), '-map', f'[{cur}]', '-map', '0:a?']

    argv += [
        '-c:v', 'libx264', '-crf', '18', '-preset', 'medium', '-pix_fmt', 'yuv420p',
        '-c:a', 'copy',
    ]
    if fast_start:
        argv += ['-movflags', '+faststart']
    argv.append(str(output_path))
    return argv


def probe_video_metrics(path: Path) -> tuple[int, int, float]:
    """Return (width, height, fps) as shown on screen, using ffprobe, with safe defaults.

    Phones store an upright video lying down plus a rotation, and ffmpeg turns the
    frames before any filter sees them: the stored size would be the wrong way round.
    """
    ffprobe = shutil.which('ffprobe')
    if not ffprobe:
        return 1280, 720, 30.0
    try:
        proc = subprocess.run(
            [
                ffprobe, '-v', 'error', '-select_streams', 'v:0',
                '-show_entries', 'stream=width,height,avg_frame_rate:stream_side_data=rotation',
                '-of', 'json', str(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=10,
        )
        data = json.loads(proc.stdout or '{}')
        stream = (data.get('streams') or [{}])[0]
        width = int(stream.get('width') or 1280)
        height = int(stream.get('height') or 720)
        turned = next((float(d['rotation']) for d in stream.get('side_data_list') or [] if 'rotation' in d), 0.0)
        if round(turned / 90) % 2:
            width, height = height, width
        rate = str(stream.get('avg_frame_rate') or '30/1')
        if '/' in rate:
            num, den = rate.split('/', 1)
            fps = float(num) / max(1.0, float(den))
        else:
            fps = float(rate)
        return max(16, width), max(16, height), max(1.0, min(120.0, fps))
    except Exception:
        return 1280, 720, 30.0


def compute_smart_scale(src_height: int, target_height: int) -> float:
    """Compute an optimal scale factor in [1.25, 4.0] to reach target_height."""
    if src_height <= 0:
        return 2.0
    ratio = float(target_height) / float(src_height)
    if ratio <= 1.05:
        # Video is already at or above target height; apply mild 1.25x detail pass
        return 1.25
    return round(max(1.25, min(4.0, ratio)), 2)


def build_pre_denoise_argv(
    src: Path,
    dst: Path,
    *,
    preview_seconds: int = 0,
    start_seconds: float = 0.0,
) -> list[str]:
    """Light pre-denoise to remove streaming compression blocks before Real-ESRGAN."""
    ffmpeg = shutil.which('ffmpeg') or 'ffmpeg'
    argv = [ffmpeg, '-y', '-hide_banner', '-loglevel', 'error']
    if start_seconds > 0:
        argv += ['-ss', f'{start_seconds:.3f}']
    argv += ['-i', str(src)]
    if preview_seconds > 0:
        argv += ['-t', str(int(preview_seconds))]
    argv += [
        '-vf', 'hqdn3d=1.2:1.2:3.5:3.5',
        '-c:v', 'libx264', '-crf', '16', '-preset', 'fast', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac' if start_seconds > 0 else 'copy',
        str(dst),
    ]
    return argv


def build_trim_preview_argv(
    src: Path,
    dst: Path,
    seconds: int = 10,
    *,
    start_seconds: float = 0.0,
) -> list[str]:
    ffmpeg = shutil.which('ffmpeg') or 'ffmpeg'
    if start_seconds > 0:
        return [
            ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
            '-ss', f'{start_seconds:.3f}',
            '-i', str(src), '-t', str(int(seconds)),
            '-c:v', 'libx264', '-crf', '16', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
            '-c:a', 'aac', '-b:a', '192k',
            str(dst),
        ]
    return [
        ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
        '-i', str(src), '-t', str(int(seconds)),
        '-c', 'copy', str(dst),
    ]


def build_lada_argv(
    exe: str,
    src: Path,
    dst: Path,
    *,
    hq: bool = True,
    weights_dir: Path | None = None,
    temp_dir: Path | None = None,
    max_clip_length: int | None = None,
    detect_face_mosaics: bool = False,
    crf: int = 18,
    fast_start: bool = False,
) -> list[str]:
    wdir = weights_dir or lada_weights_dir()
    argv = [exe, '--input', str(src), '--output', str(dst), '--device', 'cpu']
    if temp_dir is not None:
        argv += ['--temporary-directory', str(temp_dir)]
    if detect_face_mosaics:
        argv += ['--detect-face-mosaics']
    if fast_start:
        argv += ['--mp4-fast-start']
    if hq:
        if (wdir / 'lada_mosaic_detection_model_v4_accurate.pt').is_file():
            argv += ['--mosaic-detection-model', 'v4-accurate']
        full_model = wdir / 'lada_mosaic_restoration_model_generic_v1.2_full.pth'
        if full_model.is_file():
            argv += ['--mosaic-restoration-model', str(full_model)]
        clip_len = max(60, min(600, int(max_clip_length or 240)))
        crf_val = max(14, min(26, int(crf)))
        argv += [
            '--max-clip-length', str(clip_len),
            '--encoder', 'libx264',
            '--encoder-options', f'-crf {crf_val} -preset slow -pix_fmt yuv420p',
        ]
    else:
        argv += ['--mosaic-detection-model', 'v4-fast']
        if max_clip_length:
            argv += ['--max-clip-length', str(max(60, min(600, int(max_clip_length))))]
    return argv


def build_compare_hstack_argv(before: Path, after: Path, dst: Path) -> list[str]:
    """Build a side-by-side Before | After comparison MP4 for visual QA."""
    ffmpeg = shutil.which('ffmpeg') or 'ffmpeg'
    return [
        ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
        '-i', str(before),
        '-i', str(after),
        '-filter_complex', '[0:v]scale=-2:720[l];[1:v]scale=-2:720[r];[l][r]hstack=inputs=2[v]',
        '-map', '[v]', '-map', '1:a?',
        '-c:v', 'libx264', '-crf', '18', '-preset', 'fast', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-b:a', '192k',
        '-movflags', '+faststart',
        str(dst),
    ]


def build_texture_blend_argv(src: Path, dst: Path, *, cas: float = 0.35, grain: int = 4) -> list[str]:
    """Subtle CAS sharpening + natural film grain to eliminate plastic smoothness."""
    ffmpeg = shutil.which('ffmpeg') or 'ffmpeg'
    return [
        ffmpeg, '-y', '-hide_banner', '-loglevel', 'error',
        '-i', str(src),
        '-vf', f'cas={cas:.2f},noise=alls={int(grain)}:allf=t+u',
        '-c:v', 'libx264', '-crf', '18', '-preset', 'medium', '-pix_fmt', 'yuv420p',
        '-c:a', 'copy',
        '-movflags', '+faststart',
        str(dst),
    ]


def _copy_matching_subtitles(src_video: Path, dst_video: Path) -> None:
    parent = src_video.parent
    old_stem = src_video.stem
    new_stem = dst_video.stem
    if not parent.is_dir():
        return
    for entry in parent.iterdir():
        if not entry.is_file() or entry.suffix.lower() not in SUBTITLE_EXTENSIONS:
            continue
        if entry.name.startswith(old_stem + '.'):
            suffix = entry.name[len(old_stem):]
            target = dst_video.parent / (new_stem + suffix)
            if not target.exists():
                try:
                    shutil.copy2(entry, target)
                except OSError:
                    pass


class EnhanceRunner(ResumableRunner):
    """Single-worker queued background video enhancer (De-mosaic + AI Upscale + GFPGAN)."""

    KIND = 'enhance'
    export_runner = convert_runner = None  # needed to restore a saved "then export" / "then mux" step

    def __init__(self, root: Path, *, notifier=None, history=None, heavy_lock: threading.Lock | None = None, task_store=None):
        self.root = Path(root).resolve()
        self._notifier = notifier
        self._history = history
        self._heavy_lock = heavy_lock
        self._init_resume(task_store)
        self._lock = threading.RLock()
        self._state: dict[str, Any] = {'status': 'idle', 'queued': 0}
        self._queue: list[tuple[Path, str, str, bool, Any]] = []
        self._thread: threading.Thread | None = None
        self._cancelled = threading.Event()
        self._active_proc: Any = None

    def _save_item(self, item: tuple) -> dict[str, Any] | None:
        _video, rel_norm, preset, preview, opts, on_complete = item
        if preview:
            return None  # a 10 s preview is not worth repeating
        return {'path': rel_norm, 'preset': preset, 'options': opts, 'export': getattr(on_complete, 'spec', None)}

    def _restore_item(self, saved: dict[str, Any]) -> None:
        opts, step = saved['options'], saved.get('export')
        if step:
            step = MuxStep(self.convert_runner, **step) if 'mux' in step else ExportStep(self.export_runner, **step)
        self.enqueue(
            saved['path'], saved['preset'], options={**opts, 'start_time': opts['start_seconds']},
            on_complete=step or None,
        )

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
        preset: str,
        *,
        preview: bool = False,
        options: dict[str, Any] | None = None,
        on_complete=None,
    ) -> dict[str, Any]:
        if preset not in ENHANCE_PRESETS:
            raise ValueError(f'Unsupported enhance preset: {preset}')
        video = resolve_safe_path(self.root, rel_path, must_exist=True)
        if video.suffix.lower() not in VIDEO_EXTENSIONS:
            raise ValueError('Only video files can be enhanced')
        rel_norm = video.relative_to(self.root).as_posix()

        opts = dict(options or {})
        start_seconds = parse_timestamp_seconds(opts.get('start_time', 0))
        raw_dur = opts.get('duration')
        duration = 0
        if raw_dur not in (None, '', 0, '0'):
            duration = int(float(raw_dur))
            if not 1 <= duration <= 3600:
                raise ValueError('Clip duration must be between 1 and 3600 seconds')
        texture_strength = str(opts.get('texture_strength') or 'medium').strip().lower()
        if texture_strength not in TEXTURE_LEVELS:
            raise ValueError('Unsupported texture strength')
        max_clip = opts.get('max_clip_length')
        max_clip_int = int(max_clip) if max_clip not in (None, '', 0) else 0
        if max_clip_int and not 60 <= max_clip_int <= 600:
            raise ValueError('Max clip length must be between 60 and 600 frames')
        segments_raw = str(opts.get('segments') or '').strip()
        if segments_raw:
            parse_segments_spec(segments_raw)  # validate syntax upfront
        chunk_min_raw = opts.get('chunk_minutes')
        chunk_minutes = int(chunk_min_raw) if chunk_min_raw not in (None, '', 0, '0') else 0
        if chunk_minutes and not 1 <= chunk_minutes <= 60:
            raise ValueError('Chunk length must be between 1 and 60 minutes')
        delogo_mode = str(opts.get('delogo_mode') or 'delogo').strip().lower()
        if delogo_mode not in DELOGO_MODES:
            raise ValueError('Unsupported watermark removal mode')
        delogo_boxes: list[dict[str, float]] = []
        if preset == 'remove_watermark':
            delogo_boxes = normalize_delogo_boxes(opts.get('delogo_boxes'))
            if not shutil.which('ffmpeg'):
                raise ValueError('ffmpeg is not installed on this server')
        clean_opts = {
            'start_seconds': start_seconds,
            'duration': duration,
            'detect_face_mosaics': bool(opts.get('detect_face_mosaics', False)),
            'max_clip_length': max_clip_int,
            'texture_strength': texture_strength,
            'compare_side_by_side': bool(opts.get('compare_side_by_side', False)),
            'segments': segments_raw,
            'deinterlace': bool(opts.get('deinterlace', False)),
            'cap_30fps': bool(opts.get('cap_30fps', False)),
            'chunk_minutes': chunk_minutes,
            'delogo_boxes': delogo_boxes,
            'delogo_mode': delogo_mode,
        }

        spec = ENHANCE_PRESETS[preset]
        if spec['kind'] in {'demosaic_hq', 'demosaic_ultra', 'demosaic_fast', 'demosaic_upscale2x'} and not lada_bin():
            raise ValueError('Lada de-mosaic engine is not installed on this server')
        if spec['kind'] in {'upscale', 'upscale_cinema', 'demosaic_upscale2x'} and not upscale_python():
            raise ValueError('Convertor AI upscale runtime is not installed on this server')

        with self._lock:
            if self._state.get('status') == 'running' or self._paused or self._worker_busy_locked():
                self._queue.append((video, rel_norm, preset, bool(preview), clean_opts, on_complete))
                self._persist_locked()
                return self.snapshot()
            self._start_locked((video, rel_norm, preset, bool(preview), clean_opts, on_complete))
            self._persist_locked()
            return self.snapshot()

    def _start_locked(self, item: tuple) -> None:
        video, rel_norm, preset, preview, clean_opts, on_complete = item
        self._cancelled.clear()
        self._current = item
        self._state = {
            'status': 'running',
            'path': rel_norm,
            'preset': preset,
            'preview': bool(preview),
            'stage': 'queued',
            'percent': 0,
            'eta': '',
            'started_at': int(time.time()),
            'error': '',
        }
        self._thread = threading.Thread(
            target=self._worker,
            args=(video, rel_norm, preset, bool(preview), clean_opts, on_complete),
            daemon=True,
            name='uav-web-enhance',
        )
        self._worker_thread = self._thread
        self._thread.start()

    def _worker(
        self,
        first_video: Path,
        first_rel: str,
        first_preset: str,
        first_preview: bool,
        first_opts: dict[str, Any],
        first_on_complete=None,
    ) -> None:
        current: tuple[Path, str, str, bool, dict[str, Any], Any] | None = (
            first_video, first_rel, first_preset, first_preview, first_opts, first_on_complete,
        )
        while current is not None:
            video, rel_norm, preset, preview, opts, on_complete = current
            try:
                self._run_one(video, rel_norm, preset, preview=preview, options=opts, on_complete=on_complete)
            except Exception as exc:  # never let the worker die with status 'running'
                ref = log_failure(_log, 'enhance worker crashed', exc)
                with self._lock:
                    self._state['status'] = 'failed'
                    self._state['stage'] = 'failed'
                    self._state['error'] = f'Internal error ({type(exc).__name__}, ref {ref})'
                self._report_crash('AI Enhance', rel_norm, preset, self._state['error'])
            with self._lock:
                if self._finish_locked():
                    nxt = self._next_locked()
                    self._state = {
                        'status': 'running',
                        'path': nxt[1],
                        'preset': nxt[2],
                        'preview': nxt[3],
                        'stage': 'queued',
                        'percent': 0,
                        'eta': '',
                        'started_at': int(time.time()),
                        'error': '',
                    }
                    current = nxt
                else:
                    current = None
                    self._worker_thread = None  # decided to exit, under the lock
                self._persist_locked()

    def _set_stage(self, stage: str, percent: int | None = None, eta: str | None = None) -> None:
        with self._lock:
            self._state['stage'] = stage
            if percent is not None:
                self._state['percent'] = max(0, min(100, int(percent)))
            if eta is not None:
                self._state['eta'] = eta

    def _run_ffmpeg_checked(self, argv: list[str], stage: str, percent: int, label: str) -> None:
        if self._cancelled.is_set():
            raise ValueError('Cancelled by user')
        self._set_stage(stage, percent)
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
            errors='replace',
        )
        with self._lock:
            self._active_proc = proc  # so cancel() can terminate it
        try:
            _out, err = proc.communicate()
        finally:
            with self._lock:
                if self._active_proc is proc:
                    self._active_proc = None
        if self._cancelled.is_set():
            raise ValueError('Cancelled by user')
        if proc.returncode != 0:
            raise ValueError(f'{label} failed: {(err or "")[:200]}')

    def _run_lada(
        self,
        src: Path,
        dst: Path,
        *,
        hq: bool,
        pct_base: int = 0,
        pct_span: int = 100,
        temp_dir: Path | None = None,
        max_clip_length: int | None = None,
        detect_face_mosaics: bool = False,
        crf: int = 18,
        fast_start: bool = False,
    ) -> None:
        if self._cancelled.is_set():
            raise ValueError('Cancelled by user')
        exe = lada_bin()
        if not exe:
            raise ValueError('Lada binary not found')
        if temp_dir is not None:
            temp_dir.mkdir(parents=True, exist_ok=True)
        argv = build_lada_argv(
            exe, src, dst,
            hq=hq,
            temp_dir=temp_dir,
            max_clip_length=max_clip_length,
            detect_face_mosaics=detect_face_mosaics,
            crf=crf,
            fast_start=fast_start,
        )
        self._set_stage('demosaic', pct_base, '')
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            errors='replace',
        )
        with self._lock:
            self._active_proc = proc
        last_line = ''
        started = time.monotonic()
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if self._cancelled.is_set():
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    break
                text = line.strip()
                if text:
                    last_line = text
                m = _PERCENT_RE.search(text)
                if m:
                    pct = int(m.group(1))
                    eta_str = ''
                    if 2 <= pct < 100:
                        elapsed = max(0.5, time.monotonic() - started)
                        rem = (elapsed / (pct / 100.0)) - elapsed
                        if rem > 3:
                            eta_str = _fmt_eta_short(rem)
                    self._set_stage('demosaic', pct_base + int((pct / 100.0) * pct_span), eta_str)
            proc.wait()
        finally:
            with self._lock:
                self._active_proc = None
        if self._cancelled.is_set():
            raise ValueError('Cancelled by user')
        if proc.returncode != 0 or not dst.is_file():
            raise ValueError(f'Lada failed: {last_line[:200] or proc.returncode}')

    def _run_convertor_worker(
        self,
        module: str,
        job_data: dict[str, Any],
        dst: Path,
        *,
        stage: str,
        pct_base: int,
        pct_span: int,
    ) -> None:
        if self._cancelled.is_set():
            raise ValueError('Cancelled by user')
        py = upscale_python()
        if not py:
            raise ValueError('Convertor Python runtime not found')
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as tf:
            json.dump(job_data, tf)
            job_file = tf.name
        env = dict(os.environ)
        env['PYTHONPATH'] = str(convertor_root())
        self._set_stage(stage, pct_base)
        try:
            proc = subprocess.Popen(
                [py, '-m', module, job_file],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                env=env,
                text=True,
                errors='replace',
            )
            with self._lock:
                self._active_proc = proc
            last_line = ''
            assert proc.stdout is not None
            for line in proc.stdout:
                if self._cancelled.is_set():
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    break
                text = line.strip()
                if text:
                    last_line = text
                m = _PROGRESS_KV_RE.search(text)
                if m:
                    frac = float(m.group(1))
                    self._set_stage(stage, pct_base + int(frac * pct_span))
            proc.wait()
            if self._cancelled.is_set():
                raise ValueError('Cancelled by user')
            if proc.returncode != 0 or not dst.is_file():
                raise ValueError(f'{stage} failed: {last_line[:200] or proc.returncode}')
        finally:
            with self._lock:
                self._active_proc = None
            try:
                os.remove(job_file)
            except OSError:
                pass

    def _run_upscale(
        self,
        src: Path,
        dst: Path,
        *,
        model_name: str,
        scale: float,
        pct_base: int = 0,
        pct_span: int = 100,
    ) -> None:
        model_path = convertor_models_dir() / model_name
        if not model_path.is_file():
            raise ValueError(f'Upscale model not found: {model_name}')
        job_data = {
            'input': str(src),
            'output': str(dst),
            'model': str(model_path),
            'scale': float(scale),
            'tile': 512,
            'overlap': 32,
            'device': 'auto',
            'engine': 'auto',
            'cache_dir': str(convertor_models_dir() / '.ov-cache'),
            'crf': 18,
            'preset': 'medium',
            'max_frames': 0,
            'temporal': 0.025,
            'skip_same': 0.004,
            'still': False,
        }
        self._run_convertor_worker(
            'backend.upscaletool', job_data, dst,
            stage='upscale', pct_base=pct_base, pct_span=pct_span,
        )

    def _run_face_restore(self, src: Path, dst: Path, *, pct_base: int, pct_span: int) -> bool:
        paths = face_restore_paths()
        if paths is None:
            return False
        model_path, detector_path = paths
        job_data = {
            'input': str(src),
            'output': str(dst),
            'model': str(model_path),
            'detector': str(detector_path),
            'min_face': 48,
            'smooth': 0.6,
            'strength': 0.55,
            'fidelity': 0.7,
            'feather': 32,
            'max_faces': 6,
            'device': 'auto',
            'engine': 'auto',
            'cache_dir': str(convertor_models_dir() / '.ov-cache'),
            'still': False,
            'crf': 18,
            'preset': 'medium',
        }
        self._run_convertor_worker(
            'backend.facetool', job_data, dst,
            stage='face_restore', pct_base=pct_base, pct_span=pct_span,
        )
        return True

    def _run_chunked_demosaic(
        self,
        video: Path,
        final_target: Path,
        *,
        preset: str,
        hq: bool,
        crf_val: int,
        clip_len: int | None,
        detect_face: bool,
        deinterlace: bool,
        cap_30fps: bool,
        segments_raw: str,
        chunk_minutes: int,
        tex_key: str,
        tex_cas: float,
        tex_grain: int,
        tmp_dir: Path,
        lada_tmp: Path,
    ) -> None:
        total_dur = probe_video_duration(video)
        restore_ranges = parse_segments_spec(segments_raw, total_dur) if segments_raw else []
        chunk_sec = int(chunk_minutes * 60) if chunk_minutes > 0 else 0
        plan = build_timeline_plan(total_dur, restore_ranges, chunk_seconds=chunk_sec)
        if not plan:
            raise ValueError('Could not build timeline plan (video duration unavailable)')

        sig_src = json.dumps({
            'preset': preset,
            'segments': segments_raw,
            'chunk_minutes': chunk_minutes,
            'deinterlace': deinterlace,
            'cap_30fps': cap_30fps,
            'detect_face': detect_face,
            'clip_len': clip_len,
            'size': video.stat().st_size,
        }, sort_keys=True)
        sig = hashlib.sha256(sig_src.encode('utf-8')).hexdigest()[:10]
        ckpt_tag = f'.dm_ckpt_{sig}'
        ckpt_dir = video.parent / f'.{fit_stem(video.stem, len(ckpt_tag) + 1)}{ckpt_tag}'
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        (ckpt_dir / 'plan.json').write_text(json.dumps(plan, indent=2), encoding='utf-8')

        chunk_files: list[Path] = []
        n_chunks = len(plan)
        for idx, seg in enumerate(plan):
            if self._cancelled.is_set():
                raise ValueError('Cancelled by user')
            chunk_out = ckpt_dir / f'chunk_{idx:04d}.mp4'
            chunk_files.append(chunk_out)
            base_pct = int(5 + (idx / max(1, n_chunks)) * 85)
            span_pct = max(1, int(85 / max(1, n_chunks)))

            if chunk_out.is_file() and chunk_out.stat().st_size > 0:
                self._set_stage(f'resume skip chunk {idx + 1}/{n_chunks}', base_pct + span_pct, '')
                continue

            seg_start = float(seg['start'])
            seg_dur = max(0.1, float(seg['end']) - seg_start)
            part_out = ckpt_dir / f'.chunk_{idx:04d}.part.mp4'
            if seg['action'] == 'copy':
                self._run_ffmpeg_checked(
                    build_demosaic_preprocess_argv(
                        video, part_out,
                        deinterlace=deinterlace, cap_30fps=cap_30fps,
                        start_seconds=seg_start, duration=seg_dur,
                    ),
                    f'copy chunk {idx + 1}/{n_chunks}', base_pct, 'Segment copy',
                )
            else:
                chunk_in = tmp_dir / f'in_{idx:04d}.mp4'
                self._run_ffmpeg_checked(
                    build_demosaic_preprocess_argv(
                        video, chunk_in,
                        deinterlace=deinterlace, cap_30fps=cap_30fps,
                        start_seconds=seg_start, duration=seg_dur,
                    ),
                    f'prep chunk {idx + 1}/{n_chunks}', base_pct, 'Chunk preprocess',
                )
                self._run_lada(
                    chunk_in, part_out,
                    hq=hq,
                    pct_base=base_pct,
                    pct_span=span_pct,
                    temp_dir=lada_tmp,
                    max_clip_length=clip_len,
                    detect_face_mosaics=detect_face,
                    crf=crf_val,
                )
                try:
                    chunk_in.unlink()
                except OSError:
                    pass
            os.replace(part_out, chunk_out)

        list_file = tmp_dir / 'concat.txt'
        use_cas = tex_cas if (hq and tex_key != 'off') else 0.0
        use_grain = tex_grain if (hq and tex_key != 'off') else 0
        self._run_ffmpeg_checked(
            build_concat_argv(chunk_files, list_file, final_target, cas=use_cas, grain=use_grain),
            'concat_chunks', 92, 'Concat chunks',
        )
        shutil.rmtree(ckpt_dir, ignore_errors=True)

    def _run_ffmpeg_progress(
        self,
        argv: list[str],
        total_sec: float,
        stage: str,
        pct_base: int,
        pct_span: int,
        label: str,
    ) -> None:
        self._set_stage(stage, pct_base)
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors='replace',
            bufsize=1,
        )
        with self._lock:
            self._active_proc = proc
        stderr_chunks: list[str] = []

        def _drain_stderr() -> None:
            if proc.stderr is None:
                return
            try:
                while True:
                    chunk = proc.stderr.read(1024)
                    if not chunk:
                        break
                    stderr_chunks.append(chunk)
                    if sum(len(c) for c in stderr_chunks) > 4096:
                        del stderr_chunks[:-2]
            except Exception:
                pass

        err_thread = threading.Thread(target=_drain_stderr, daemon=True)
        err_thread.start()
        started = time.monotonic()
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                if self._cancelled.is_set():
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    break
                if line.startswith('out_time_us='):
                    try:
                        cur_sec = int(line.split('=', 1)[1].strip()) / 1_000_000.0
                    except ValueError:
                        continue
                    if total_sec > 0.5 and cur_sec > 0:
                        frac = min(1.0, max(0.0, cur_sec / total_sec))
                        pct = pct_base + int(frac * pct_span)
                        elapsed = max(0.5, time.monotonic() - started)
                        eta_s = (elapsed / frac) - elapsed if frac > 0.02 else 0.0
                        self._set_stage(stage, pct, eta=_fmt_eta_short(eta_s) if eta_s > 3 else '')
            rc = proc.wait()
            err_thread.join(timeout=2.0)
            stderr_tail = ''.join(stderr_chunks)[-280:].strip()
        finally:
            with self._lock:
                if self._active_proc is proc:
                    self._active_proc = None
        if self._cancelled.is_set():
            raise RuntimeError('Cancelled by user')
        if rc != 0:
            raise RuntimeError(f'{label} failed: {stderr_tail or f"exit {rc}"}')

    def _run_one(
        self,
        video: Path,
        rel_norm: str,
        preset: str,
        *,
        preview: bool = False,
        options: dict[str, Any] | None = None,
        on_complete=None,
    ) -> None:
        opts = options or {}
        start_s = float(opts.get('start_seconds') or 0.0)
        clip_dur = int(opts.get('duration') or (10 if preview else 0))
        detect_face = bool(opts.get('detect_face_mosaics', False))
        custom_clip_len = int(opts.get('max_clip_length') or 0)
        tex_key = str(opts.get('texture_strength') or 'medium').strip().lower()
        tex_cas, tex_grain = TEXTURE_LEVELS.get(tex_key, (0.35, 4))
        compare_sbs = bool(opts.get('compare_side_by_side', False))
        segments_raw = str(opts.get('segments') or '').strip()
        deinterlace = bool(opts.get('deinterlace', False))
        cap_30fps = bool(opts.get('cap_30fps', False))
        chunk_minutes = int(opts.get('chunk_minutes') or 0)

        spec = ENHANCE_PRESETS[preset]
        if preview or clip_dur > 0:
            clip_tag = f'.preview{clip_dur}s' if preview and start_s <= 0 and clip_dur == 10 else f'.clip{int(start_s)}s-{clip_dur}s'
        elif segments_raw:
            clip_tag = '.segments'
        else:
            clip_tag = ''
        sbs_tag = '.compare' if compare_sbs else ''
        out_path = output_path(video, f"{spec['suffix']}{clip_tag}{sbs_tag}", '.mp4')

        tmp_dir = Path(tempfile.mkdtemp(prefix='.enhance_', dir=str(video.parent)))
        lada_tmp = tmp_dir / 'lada_tmp'
        heavy_acquired = False
        finished_ok = False
        try:
            from .metrics import acquire_heavy_lock
            if not acquire_heavy_lock(
                self._heavy_lock, self._cancelled,
                lambda: self._set_stage('waiting_resource', 0),
            ):
                raise ValueError('Cancelled by user')
            heavy_acquired = True
            # The steps in between are kept until the end, next to the result. A clip is small.
            require_space(video.parent, 0 if preview or clip_dur > 0 else video.stat().st_size * 3)
            source = video
            kind = spec['kind']
            final_target = (tmp_dir / 'enhanced_final.mp4') if compare_sbs else out_path

            is_pure_demosaic = kind in {'demosaic_fast', 'demosaic_hq', 'demosaic_ultra'}
            use_chunked = is_pure_demosaic and not preview and clip_dur == 0 and (bool(segments_raw) or chunk_minutes > 0)

            if use_chunked:
                hq_flag = kind != 'demosaic_fast'
                crf_val = 17 if kind == 'demosaic_ultra' else 18
                default_clip = 300 if kind == 'demosaic_ultra' else (240 if hq_flag else None)
                self._run_chunked_demosaic(
                    video, final_target,
                    preset=preset,
                    hq=hq_flag,
                    crf_val=crf_val,
                    clip_len=custom_clip_len or default_clip,
                    detect_face=detect_face,
                    deinterlace=deinterlace,
                    cap_30fps=cap_30fps,
                    segments_raw=segments_raw,
                    chunk_minutes=chunk_minutes,
                    tex_key=tex_key,
                    tex_cas=tex_cas,
                    tex_grain=tex_grain,
                    tmp_dir=tmp_dir,
                    lada_tmp=lada_tmp,
                )
            else:
                if clip_dur > 0 and kind not in {'upscale_cinema'}:
                    trimmed = tmp_dir / 'clip_input.mp4'
                    if deinterlace or cap_30fps:
                        self._run_ffmpeg_checked(
                            build_demosaic_preprocess_argv(
                                video, trimmed,
                                deinterlace=deinterlace, cap_30fps=cap_30fps,
                                start_seconds=start_s, duration=float(clip_dur),
                            ),
                            'preprocess_clip', 2, 'Preprocess clip',
                        )
                    else:
                        self._run_ffmpeg_checked(
                            build_trim_preview_argv(video, trimmed, clip_dur, start_seconds=start_s),
                            'trim_clip', 2, 'Clip trim',
                        )
                    source = trimmed
                elif (deinterlace or cap_30fps) and kind in {'demosaic_fast', 'demosaic_hq', 'demosaic_ultra', 'demosaic_upscale2x'}:
                    prepped = tmp_dir / 'prepped.mp4'
                    self._run_ffmpeg_checked(
                        build_demosaic_preprocess_argv(video, prepped, deinterlace=deinterlace, cap_30fps=cap_30fps),
                        'preprocess', 3, 'Deinterlace / FPS preprocess',
                    )
                    source = prepped

                if kind == 'demosaic_fast':
                    self._run_lada(
                        source, final_target,
                        hq=False, pct_base=5, pct_span=90 if compare_sbs else 95,
                        temp_dir=lada_tmp,
                        max_clip_length=custom_clip_len or None,
                        detect_face_mosaics=detect_face,
                        fast_start=not compare_sbs,
                    )
                elif kind in {'demosaic_hq', 'demosaic_ultra'}:
                    is_ultra = kind == 'demosaic_ultra'
                    default_clip = 300 if is_ultra else 240
                    crf_val = 17 if is_ultra else 18
                    raw_restored = tmp_dir / 'restored.mp4' if tex_key != 'off' else final_target
                    self._run_lada(
                        source, raw_restored,
                        hq=True, pct_base=5, pct_span=83 if tex_key != 'off' else 92,
                        temp_dir=lada_tmp,
                        max_clip_length=custom_clip_len or default_clip,
                        detect_face_mosaics=detect_face,
                        crf=crf_val,
                        fast_start=(tex_key == 'off' and not compare_sbs),
                    )
                    if tex_key != 'off':
                        self._run_ffmpeg_checked(
                            build_texture_blend_argv(raw_restored, final_target, cas=tex_cas, grain=tex_grain),
                            'texture_blend', 90, 'Texture blend',
                        )
                elif kind == 'demosaic_upscale2x':
                    raw_restored = tmp_dir / 'restored.mp4'
                    upscaled = tmp_dir / 'upscaled.mp4'
                    self._run_lada(
                        source, raw_restored,
                        hq=True, pct_base=5, pct_span=35,
                        temp_dir=lada_tmp,
                        max_clip_length=custom_clip_len or 240,
                        detect_face_mosaics=detect_face,
                    )
                    self._run_upscale(
                        raw_restored, upscaled,
                        model_name='realesr-general-x4v3.pth', scale=2.0,
                        pct_base=40, pct_span=35,
                    )
                    stage_in = upscaled
                    face_out = tmp_dir / 'faced.mp4'
                    if self._run_face_restore(upscaled, face_out, pct_base=75, pct_span=15):
                        stage_in = face_out
                    if tex_key != 'off':
                        self._run_ffmpeg_checked(
                            build_texture_blend_argv(stage_in, final_target, cas=min(tex_cas, 0.35), grain=min(tex_grain, 4)),
                            'texture_blend', 92, 'Texture blend',
                        )
                    else:
                        shutil.move(str(stage_in), str(final_target))
                elif kind == 'upscale_cinema':
                    stage_in = source
                    if spec.get('pre_denoise') or clip_dur > 0:
                        denoised = tmp_dir / 'denoised.mp4'
                        self._run_ffmpeg_checked(
                            build_pre_denoise_argv(source, denoised, preview_seconds=clip_dur, start_seconds=start_s),
                            'pre_denoise', 5, 'Pre-denoise',
                        )
                        stage_in = denoised
                    if 'target_height' in spec:
                        # "1080p" is the short side: an upright 1080p video is 1080x1920.
                        src_w, src_h, _ = probe_video_metrics(stage_in)
                        scale = compute_smart_scale(min(src_w, src_h), int(spec['target_height']))
                    else:
                        scale = float(spec.get('scale', 2.0))
                    upscaled = tmp_dir / 'upscaled.mp4'
                    self._run_upscale(
                        stage_in, upscaled,
                        model_name=str(spec['model']), scale=scale,
                        pct_base=10, pct_span=58 if spec.get('face_restore') else 78,
                    )
                    after_up = upscaled
                    if spec.get('face_restore'):
                        faced = tmp_dir / 'faced.mp4'
                        if self._run_face_restore(upscaled, faced, pct_base=68, pct_span=22):
                            after_up = faced
                    self._run_ffmpeg_checked(
                        build_texture_blend_argv(after_up, final_target, cas=0.25, grain=3),
                        'texture_blend', 92, 'Texture blend',
                    )
                elif kind == 'upscale':
                    self._run_upscale(
                        source, final_target,
                        model_name=str(spec['model']), scale=float(spec['scale']),
                        pct_base=5, pct_span=90 if compare_sbs else 95,
                    )
                elif kind == 'remove_watermark':
                    wm_boxes = list(opts.get('delogo_boxes') or [])
                    wm_mode = str(opts.get('delogo_mode') or 'delogo')
                    vw, vh, _ = probe_video_metrics(source)
                    src_dur = probe_video_duration(source)
                    self._run_ffmpeg_progress(
                        build_watermark_remove_argv(
                            source, final_target,
                            width=vw, height=vh,
                            boxes=wm_boxes,
                            mode=wm_mode,
                            fast_start=not compare_sbs,
                        ),
                        src_dur,
                        f'remove_watermark ({wm_mode})',
                        5,
                        90 if compare_sbs else 95,
                        'Watermark removal',
                    )
                else:
                    raise ValueError(f'Unknown preset kind: {kind}')

            if compare_sbs:
                self._run_ffmpeg_checked(
                    build_compare_hstack_argv(source, final_target, out_path),
                    'compare_split', 96, 'Before/After split',
                )

            if self._cancelled.is_set():
                raise ValueError('Cancelled by user')
            _copy_matching_subtitles(video, out_path)
            rel_out = out_path.relative_to(self.root).as_posix()
            with self._lock:
                self._state.update({
                    'status': 'completed',
                    'stage': 'done',
                    'percent': 100,
                    'eta': '',
                    'output': rel_out,
                    'finished_at': int(time.time()),
                })
            finished_ok = True
            if self._notifier and not callable(on_complete):
                self._notifier.notify('completed', f'AI Enhance ({preset}) completed', rel_out)
            if self._history:
                out_sz = out_path.stat().st_size if out_path.is_file() else 0
                self._history.record('enhance', 'completed', rel_out, detail=preset, size=out_sz)
            if callable(on_complete):
                try:
                    on_complete(rel_out)
                except Exception as exc:  # the enhanced file is fine: say why it went no further
                    log_failure(_log, f'Next step after AI Enhance ({preset}) failed', exc, traceback=False)
                    if self._notifier:
                        self._notifier.notify('failed', f'AI Enhance ({preset}) done, but the next step failed',
                                              f'{rel_out}: {public_error(exc, type(exc).__name__)}')
        except Exception as exc:
            # out_path was a fresh name for this run: drop the partial result.
            try:
                if not finished_ok and out_path.is_file():
                    out_path.unlink()
            except OSError:
                pass
            if self._stopping():
                return
            cancelled = self._cancelled.is_set()
            with self._lock:
                self._active_proc = None
                self._state.update({
                    'status': 'cancelled' if cancelled else 'failed',
                    'error': 'Cancelled by user' if cancelled else public_error(exc, 'Enhancement failed'),
                    'finished_at': int(time.time()),
                })
            if not cancelled:
                log_failure(_log, f'AI Enhance ({preset}) failed', exc, traceback=False)
            if self._notifier and not cancelled:
                self._notifier.notify('failed', f'AI Enhance ({preset}) failed', f'{rel_norm}: {public_error(exc, type(exc).__name__)}')
            if self._history:
                self._history.record(
                    'enhance', 'cancelled' if cancelled else 'failed', rel_norm,
                    detail='Cancelled by user' if cancelled else public_error(exc, type(exc).__name__, limit=200),
                )
        finally:
            if heavy_acquired and self._heavy_lock is not None:
                try:
                    self._heavy_lock.release()
                except RuntimeError:
                    pass
            shutil.rmtree(tmp_dir, ignore_errors=True)
