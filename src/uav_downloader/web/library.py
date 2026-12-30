"""Safe, root-jailed video and subtitle library manager for the Web UI."""
from __future__ import annotations

from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
from .errors import get_logger, log_failure, public_error
from .runner_pause import ExportStep, ResumableRunner

_log = get_logger('web.library')

VIDEO_EXTENSIONS = frozenset({
    '.mp4', '.mkv', '.avi', '.mov', '.webm', '.ts',
    '.wmv', '.flv', '.m4v', '.mpg', '.mpeg',
})
SUBTITLE_EXTENSIONS = frozenset({'.srt'})
IMAGE_EXTENSIONS = frozenset({'.jpg', '.jpeg', '.png', '.webp'})
# Pictures that can be sent to the cloud on their own; covers stay with IMAGE_EXTENSIONS.
PHOTO_EXTENSIONS = IMAGE_EXTENSIONS | {'.gif', '.bmp', '.avif', '.heic', '.heif', '.tif', '.tiff', '.jfif'}
MAX_SUBTITLE_BYTES = 5 * 1024 * 1024
_LANG_SUFFIXES = (
    ('.zh-TW.srt', 'zh-TW'),
    ('.th.srt', 'th'),
    ('.ja.srt', 'ja'),
    ('.en.srt', 'en'),
    ('.srt', 'srt'),
)
_INVALID_NAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_segment(value: str) -> str:
    cleaned = _INVALID_NAME_RE.sub('_', str(value or '').strip()).strip(' .')
    if not cleaned or cleaned in {'.', '..'}:
        raise ValueError('Invalid file or folder name')
    if len(cleaned) > 180:
        cleaned = cleaned[:180].rstrip(' .')
    if not cleaned:
        raise ValueError('Invalid file or folder name')
    return cleaned


MAX_NAME_BYTES = 255  # ext4; Thai takes 3 bytes per character
_NAME_ROOM = 30       # for a "_<time>" and the longest companion file, ".uav-subtitles.json"
# An ID as in xHamster file names. A capital or a digit is needed after 'xh', or a title that
# ends with a word such as 'xhamster' would count.
XHAMSTER_ID = r'xh(?=[a-z]*[A-Z0-9])[A-Za-z0-9]{4,12}'
_NAME_TAGS_RE = re.compile(rf'(?:[ _](?:{XHAMSTER_ID}|[0-9]{{5,12}}))?(?:\.[a-z0-9-]{{1,20}}){{0,3}}$')


def fit_stem(stem: str, extra: int) -> str:
    """``stem``, shortened if needed so ``extra`` more bytes still make a legal file name.

    The end of the title goes; the code at the start, an xHamster ID and tags like ``.demosaic-hq`` stay.
    """
    room = MAX_NAME_BYTES - extra
    if len(stem.encode('utf-8', 'surrogateescape')) <= room:
        return stem
    tags = _NAME_TAGS_RE.search(stem).group()
    head = stem[:len(stem) - len(tags)].encode('utf-8', 'surrogateescape')[:room - len(tags)]
    return head.decode('utf-8', 'ignore').rstrip(' .') + tags


def output_path(video: Path, tag: str, ext: str) -> Path:
    """A free name beside ``video`` for a file made from it: ``<stem><tag><ext>``."""
    stem = fit_stem(video.stem, len(tag) + _NAME_ROOM) + tag
    out = video.parent / f'{stem}{ext}'
    return video.parent / f'{stem}_{int(time.time())}{ext}' if out.exists() else out


def resolve_safe_path(root: Path, rel_path: str, *, must_exist: bool = True) -> Path:
    """Resolve a relative path strictly inside ``root`` without symlink escape."""
    if not isinstance(rel_path, str):
        raise ValueError('Invalid path')
    raw = rel_path.strip()
    if (
        not raw
        or raw.startswith(('/', '\\'))
        or '\x00' in raw
        or '\\' in raw
    ):
        raise ValueError('Invalid relative path')
    parts = raw.split('/')
    if any(part in {'', '.', '..'} for part in parts):
        raise ValueError('Path traversal is not allowed')
    if any(part.startswith('.') for part in parts):
        raise ValueError('Hidden files are not accessible')
    root_resolved = Path(root).resolve()
    candidate = root_resolved.joinpath(*parts)
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root_resolved) or resolved == root_resolved:
        raise ValueError('Path escapes download root')
    if must_exist and not resolved.is_file():
        raise FileNotFoundError(rel_path)
    return resolved


def _subtitle_lang_and_stem(filename: str) -> tuple[str, str] | None:
    lower = filename.lower()
    for suffix, lang in _LANG_SUFFIXES:
        if lower.endswith(suffix.lower()):
            return lang, filename[: -len(suffix)]
    return None


def _read_info_json(path: Path) -> dict:
    try:
        if not path.is_file() or path.stat().st_size > 256 * 1024:
            return {}
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}


def _sidecar_paths_for_video(video_path: Path) -> list[Path]:
    parent = video_path.parent
    stem = video_path.stem
    sidecars: list[Path] = []
    if not parent.is_dir():
        return sidecars
    # "x.webm" beside "x.mp4" (Convertor saves its results like that) shares
    # x's subtitles and info: deleting or moving one must leave them behind.
    for entry in parent.iterdir():
        if (entry != video_path and entry.stem == stem and entry.is_file()
                and entry.suffix.lower() in VIDEO_EXTENSIONS):
            return sidecars
    for entry in parent.iterdir():
        if not entry.is_file() or entry == video_path:
            continue
        name = entry.name
        if name == stem + '.info.json' or name == '.' + stem + '.uav_subtitles.json':
            sidecars.append(entry)
            continue
        if name == stem + '.uav_subtitles.json' or name == '.' + stem + '.jable_subtitles.json':
            sidecars.append(entry)
            continue
        if entry.suffix.lower() in IMAGE_EXTENSIONS and entry.stem == stem:
            sidecars.append(entry)
            continue
        sub = _subtitle_lang_and_stem(name)
        if sub is not None and sub[1] == stem:
            sidecars.append(entry)
    return sidecars


_COPY_NUMBER_RE = re.compile(r' \(\d+\)$')
_CODE_RE = re.compile(r'(?<![A-Za-z0-9])(FC2-?PPV|[A-Za-z]{2,6})-?(\d{2,7})(?![0-9])', re.I)
COVER_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp')


def video_code(name: str) -> str:
    """Normalized product code such as 'SSIS-123' from a file name ('' if none)."""
    m = _CODE_RE.search(name)
    if not m:
        return ''
    return f"{m.group(1).upper().replace('FC2PPV', 'FC2-PPV')}-{m.group(2)}"


def find_cover(folder: Path, stem: str, names: set[str]) -> str | None:
    """Cover saved next to the video (<stem>.jpg); converted copies fall back to the original's."""
    cand = stem
    while True:
        for ext in COVER_EXTENSIONS:
            if cand + ext in names:
                return cand + ext
        if '.' not in cand:
            return None
        cand = cand.rsplit('.', 1)[0]


def _mark_variants(videos: list[dict]) -> None:
    """Set ``variant_of`` (the original's path) on converted copies.

    A copy sits in the original's folder and is named like it: another
    extension ("x.webm"), a number ("x (2).mp4") or a suffix ("x_720p.mp4").
    The original is the plain name: the one with a source URL, else the oldest.
    """
    by_stem: dict[tuple[str, str], list[dict]] = {}
    for v in videos:
        by_stem.setdefault((v['folder'], v['stem']), []).append(v)
    originals = {
        key: min(group, key=lambda v: (not v['url'], v['mtime'], v['path']))
        for key, group in by_stem.items()
    }
    for v in videos:
        stem = _COPY_NUMBER_RE.sub('', v['stem'])
        bases = [stem] + [stem[:i] for i in range(len(stem) - 1, 0, -1) if stem[i] == '_']
        for base in bases:
            original = originals.get((v['folder'], base))
            if original is not None and original is not v and (
                    not v['url'] or v['stem'] == original['stem']):
                v['variant_of'] = original['path']
                break


def scan_library(root: Path, subtitle_task: dict | None = None) -> dict:
    root_resolved = Path(root).resolve()
    root_resolved.mkdir(parents=True, exist_ok=True)
    videos: list[dict] = []
    folders: set[str] = set()
    total_bytes = 0

    for dirpath, dirnames, filenames in os.walk(root_resolved):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith('.'))
        current = Path(dirpath)
        rel_dir = current.relative_to(root_resolved)
        folder_label = '' if rel_dir == Path('.') else rel_dir.as_posix()
        if folder_label:
            folders.add(folder_label)

        subtitles_by_stem: dict[str, list[dict]] = {}
        name_set = set(filenames)
        for fname in sorted(filenames):
            if fname.startswith('.'):
                continue
            fpath = current / fname
            if fpath.is_symlink():
                continue
            sub = _subtitle_lang_and_stem(fname)
            if sub is not None:
                lang, stem = sub
                try:
                    st = fpath.stat()
                except OSError:
                    continue
                subtitles_by_stem.setdefault(stem, []).append({
                    'lang': lang,
                    'name': fname,
                    'path': fpath.relative_to(root_resolved).as_posix(),
                    'size': st.st_size,
                    'mtime': int(st.st_mtime),
                })

        for fname in sorted(filenames):
            if fname.startswith('.'):
                continue
            fpath = current / fname
            if fpath.is_symlink() or fpath.suffix.lower() not in VIDEO_EXTENSIONS:
                continue
            try:
                st = fpath.stat()
            except OSError:
                continue
            total_bytes += st.st_size
            info = _read_info_json(current / (fpath.stem + '.info.json'))
            actresses = [
                str(a).strip() for a in (info.get('actresses') or [])
                if str(a or '').strip()
            ]
            if not actresses and folder_label and folder_label != 'Unknown':
                actresses = [folder_label.split('/')[0]]
            subs = subtitles_by_stem.get(fpath.stem, [])
            stem_low = fpath.stem.lower()
            badges: list[str] = []
            if any(s['lang'] == 'th' for s in subs):
                badges.append('TH Sub')
            if any(s['lang'] == 'ja' for s in subs):
                badges.append('JA Sub')
            if '.demosaic' in stem_low:
                badges.append('De-mosaic')
            if '.upscale' in stem_low:
                badges.append('Upscale')
            if '.clean' in stem_low:
                badges.append('Clean')
            if '.softsub' in stem_low:
                badges.append('Softsub')
            if '.hardsub' in stem_low:
                badges.append('Hardsub')
            if '.trim' in stem_low:
                badges.append('Trim')
            videos.append({
                'path': fpath.relative_to(root_resolved).as_posix(),
                'name': fpath.name,
                'stem': fpath.stem,
                'folder': folder_label,
                'actresses': actresses,
                'size': st.st_size,
                'mtime': int(st.st_mtime),
                'subtitles': subs,
                'badges': badges,
                'has_th_sub': any(s['lang'] == 'th' for s in subs),
                'is_enhanced': any(
                    tag in stem_low for tag in ('.demosaic', '.upscale', '.clean', '.softsub', '.hardsub', '.trim')
                ),
                'url': str(info.get('url') or ''),
                'code': video_code(fpath.name),
                'cover': (lambda c: (current / c).relative_to(root_resolved).as_posix() if c else '')(
                    find_cover(current, fpath.stem, name_set)),
            })

    _mark_variants(videos)
    videos.sort(key=lambda item: item['mtime'], reverse=True)
    disk = shutil.disk_usage(root_resolved)
    return {
        'root': str(root_resolved),
        'total_videos': len(videos),
        'total_bytes': total_bytes,
        'disk_free_bytes': disk.free,
        'disk_total_bytes': disk.total,
        'folders': sorted(folders),
        'videos': videos,
        'subtitle_task': dict(subtitle_task) if subtitle_task else {'status': 'idle'},
    }


def read_subtitle_file(root: Path, rel_path: str) -> dict:
    target = resolve_safe_path(root, rel_path, must_exist=True)
    if target.suffix.lower() not in SUBTITLE_EXTENSIONS:
        raise ValueError('Only .srt subtitle files can be viewed or edited')
    size = target.stat().st_size
    if size > MAX_SUBTITLE_BYTES:
        raise ValueError('Subtitle file is too large to edit')
    content = target.read_text(encoding='utf-8', errors='replace')
    return {
        'path': target.relative_to(Path(root).resolve()).as_posix(),
        'name': target.name,
        'size': size,
        'content': content,
    }


def save_subtitle_file(root: Path, rel_path: str, content: str) -> dict:
    if not isinstance(content, str):
        raise ValueError('Subtitle content must be text')
    encoded = content.encode('utf-8')
    if len(encoded) > MAX_SUBTITLE_BYTES:
        raise ValueError('Subtitle content is too large')
    target = resolve_safe_path(root, rel_path, must_exist=False)
    if target.suffix.lower() not in SUBTITLE_EXTENSIONS:
        raise ValueError('Only .srt subtitle files can be saved')
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix='.srt.', suffix='.tmp', dir=str(target.parent))
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.remove(tmp_name)
            except OSError:
                pass
    return {
        'path': target.relative_to(Path(root).resolve()).as_posix(),
        'size': len(encoded),
    }


_SRT_TIMING_LINE_RE = re.compile(
    r'^(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})(.*)$'
)


def _hms_to_ms(h: str, m: str, s: str, ms: str) -> int:
    return ((int(h) * 3600) + (int(m) * 60) + int(s)) * 1000 + int(ms)


def _ms_to_hms(total_ms: int) -> str:
    clamped = max(0, int(total_ms))
    hours, rem = divmod(clamped, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1_000)
    return f'{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}'


def shift_srt_timestamps(content: str, offset_ms: int) -> dict:
    """Shift all SRT cue timestamps by ``offset_ms`` milliseconds (clamped >= 0)."""
    if isinstance(offset_ms, bool) or not isinstance(offset_ms, int):
        raise ValueError('offset_ms must be an integer')
    if abs(offset_ms) > 3_600_000:
        raise ValueError('offset_ms must be within +/- 3,600,000 ms (1 hour)')
    cues_shifted = 0
    out_lines: list[str] = []
    for line in content.splitlines(keepends=False):
        m = _SRT_TIMING_LINE_RE.match(line.strip())
        if m:
            start_ms = _hms_to_ms(m.group(1), m.group(2), m.group(3), m.group(4))
            end_ms = _hms_to_ms(m.group(5), m.group(6), m.group(7), m.group(8))
            tail = m.group(9) or ''
            new_start = max(0, start_ms + offset_ms)
            new_end = max(new_start, end_ms + offset_ms)
            out_lines.append(f'{_ms_to_hms(new_start)} --> {_ms_to_hms(new_end)}{tail}')
            cues_shifted += 1
        else:
            out_lines.append(line)
    ending = '\n' if content.endswith('\n') else ''
    return {
        'content': '\n'.join(out_lines) + ending,
        'cues_shifted': cues_shifted,
        'offset_ms': offset_ms,
    }


def replace_srt_text(
    content: str,
    find: str,
    replace: str,
    *,
    case_sensitive: bool = False,
) -> dict:
    """Find & replace text across SRT cue dialogue lines only (preserving indices & timestamps)."""
    if not isinstance(find, str) or not find:
        raise ValueError('Find text must not be empty')
    if not isinstance(replace, str):
        raise ValueError('Replace text must be a string')
    flags = 0 if case_sensitive else re.IGNORECASE
    pattern = re.compile(re.escape(find), flags)
    replacements = 0
    cues_changed = 0
    out_lines: list[str] = []
    for line in content.splitlines(keepends=False):
        stripped = line.strip()
        if stripped.isdigit() or _SRT_TIMING_LINE_RE.match(stripped) or not stripped:
            out_lines.append(line)
            continue
        new_line, count = pattern.subn(lambda _m: replace, line)
        if count:
            replacements += count
            cues_changed += 1
        out_lines.append(new_line)
    ending = '\n' if content.endswith('\n') else ''
    return {
        'content': '\n'.join(out_lines) + ending,
        'replacements': replacements,
        'cues_changed': cues_changed,
    }


def transform_subtitle_file(
    root: Path,
    rel_path: str,
    action: str,
    *,
    offset_ms: int = 0,
    find: str = '',
    replace: str = '',
    case_sensitive: bool = False,
    save: bool = True,
) -> dict:
    """Apply ``shift`` or ``replace`` to a subtitle file and optionally save atomically."""
    info = read_subtitle_file(root, rel_path)
    if action == 'shift':
        res = shift_srt_timestamps(info['content'], offset_ms)
    elif action == 'replace':
        res = replace_srt_text(info['content'], find, replace, case_sensitive=case_sensitive)
    else:
        raise ValueError(f'Unsupported subtitle transform action: {action}')
    saved_size = info['size']
    if save:
        saved = save_subtitle_file(root, info['path'], res['content'])
        saved_size = saved['size']
    return {
        'path': info['path'],
        'size': saved_size,
        'saved': bool(save),
        **res,
    }


def move_video_bundle(
    root: Path,
    rel_path: str,
    *,
    new_folder: str | None = None,
    new_stem: str | None = None,
) -> dict:
    root_resolved = Path(root).resolve()
    video = resolve_safe_path(root_resolved, rel_path, must_exist=True)
    if video.suffix.lower() not in VIDEO_EXTENSIONS:
        raise ValueError('Only video files can be moved as a bundle')

    old_stem = video.stem
    old_parent = video.parent
    target_stem = sanitize_segment(new_stem) if (new_stem is not None and str(new_stem).strip()) else old_stem

    if new_folder is None:
        target_dir = old_parent
    else:
        cleaned_folder = str(new_folder).strip()
        if cleaned_folder == '':
            target_dir = root_resolved
        else:
            target_dir = root_resolved / sanitize_segment(cleaned_folder)

    target_dir_resolved = target_dir.resolve()
    if not target_dir_resolved.is_relative_to(root_resolved):
        raise ValueError('Destination escapes download root')
    target_video = target_dir_resolved / (target_stem + video.suffix)
    if target_video == video:
        return {'path': video.relative_to(root_resolved).as_posix()}
    if target_video.exists():
        raise ValueError('A video with that name already exists in the destination folder')

    sidecars = _sidecar_paths_for_video(video)
    target_dir_resolved.mkdir(parents=True, exist_ok=True)
    moved: list[tuple[Path, Path]] = []
    try:
        shutil.move(str(video), str(target_video))
        moved.append((video, target_video))
        for src in sidecars:
            name = src.name
            if name.startswith('.' + old_stem):
                new_name = '.' + target_stem + name[len('.' + old_stem):]
            elif name.startswith(old_stem):
                new_name = target_stem + name[len(old_stem):]
            else:
                continue
            dst = target_dir_resolved / new_name
            if dst.exists():
                continue
            shutil.move(str(src), str(dst))
            moved.append((src, dst))
    except Exception:
        for src, dst in reversed(moved):
            try:
                if dst.exists() and not src.exists():
                    shutil.move(str(dst), str(src))
            except OSError:
                pass
        raise

    # Update primary_actress in .info.json if moved to an actress subfolder
    info_path = target_dir_resolved / (target_stem + '.info.json')
    if info_path.is_file() and target_dir_resolved != root_resolved:
        info = _read_info_json(info_path)
        if info:
            folder_name = target_dir_resolved.name
            info['primary_actress'] = folder_name
            actresses = list(info.get('actresses') or [])
            if folder_name not in actresses and folder_name != 'Unknown':
                actresses.insert(0, folder_name)
                info['actresses'] = actresses
            try:
                info_path.write_text(
                    json.dumps(info, ensure_ascii=False, indent=2) + '\n',
                    encoding='utf-8',
                )
            except OSError:
                pass

    # Clean up empty old actress folder (never delete root)
    if old_parent != root_resolved and old_parent.is_dir():
        try:
            if not any(old_parent.iterdir()):
                old_parent.rmdir()
        except OSError:
            pass

    return {'path': target_video.relative_to(root_resolved).as_posix()}


def delete_library_item(root: Path, rel_path: str, *, include_sidecars: bool = False) -> dict:
    root_resolved = Path(root).resolve()
    target = resolve_safe_path(root_resolved, rel_path, must_exist=True)
    ext = target.suffix.lower()
    if ext not in VIDEO_EXTENSIONS and ext not in SUBTITLE_EXTENSIONS:
        raise ValueError('Only video or subtitle files can be deleted')

    deleted: list[str] = []
    parent = target.parent
    if include_sidecars and ext in VIDEO_EXTENSIONS:
        for sidecar in _sidecar_paths_for_video(target):
            try:
                sidecar.unlink()
                deleted.append(sidecar.relative_to(root_resolved).as_posix())
            except FileNotFoundError:
                pass

    target.unlink()
    deleted.append(target.relative_to(root_resolved).as_posix())

    if parent != root_resolved and parent.is_dir():
        try:
            if not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            pass
    return {'deleted': deleted}


_SRT_TIME_RE = re.compile(r'(\d{2}:\d{2}:\d{2}),(\d{3})')


def srt_to_vtt(text: str) -> str:
    """Convert SubRip (.srt) text into browser-native WebVTT (.vtt)."""
    body = str(text or '').lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
    converted = _SRT_TIME_RE.sub(r'\1.\2', body)
    return 'WEBVTT\n\n' + converted.strip() + '\n'


def _mask_secret(value: str) -> str:
    raw = str(value or '').strip()
    if not raw:
        return ''
    if len(raw) <= 8:
        return '*' * len(raw)
    return raw[:4] + '...' + raw[-4:]


class GroqSettingsStore:
    """Persist optional Groq Whisper API key & model in state_dir (chmod 600)."""

    def __init__(self, state_dir: Path):
        self._path = Path(state_dir).resolve() / 'groq_settings.json'
        self._lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        from uav_downloader.subtitles import engine as subtitle_engine
        if not self._path.is_file():
            return
        try:
            data = json.loads(self._path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                subtitle_engine.configure_groq(
                    api_key=data.get('api_key'),
                    model=data.get('model'),
                )
        except Exception:
            pass

    def update(self, *, api_key: str | None = None, model: str | None = None) -> dict:
        from uav_downloader.subtitles import engine as subtitle_engine
        with self._lock:
            current = {}
            if self._path.is_file():
                try:
                    loaded = json.loads(self._path.read_text(encoding='utf-8'))
                    if isinstance(loaded, dict):
                        current = loaded
                except Exception:
                    pass
            if api_key is not None:
                cleaned_key = str(api_key).strip()
                if cleaned_key:
                    current['api_key'] = cleaned_key
                else:
                    current.pop('api_key', None)
                subtitle_engine.configure_groq(api_key=cleaned_key)
            if model is not None:
                cleaned_model = str(model).strip()
                if cleaned_model not in subtitle_engine.GROQ_WHISPER_MODELS:
                    raise ValueError('Unsupported Groq Whisper model')
                current['model'] = cleaned_model
                subtitle_engine.configure_groq(model=cleaned_model)
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix('.tmp')
            tmp.write_text(json.dumps(current, ensure_ascii=True, indent=2) + '\n', encoding='utf-8')
            if os.name != 'nt':
                os.chmod(tmp, 0o600)
            os.replace(tmp, self._path)
        return self.status()

    def status(self) -> dict:
        from uav_downloader.subtitles import engine as subtitle_engine
        key = subtitle_engine.groq_api_key()
        return {
            'groq_configured': bool(key),
            'groq_masked_key': _mask_secret(key),
            'groq_model': subtitle_engine.groq_whisper_model(),
            'groq_models': list(subtitle_engine.GROQ_WHISPER_MODELS),
        }


class TranslationLlmStore:
    """Persist optional OpenAI / Groq LLM translation settings (chmod 600)."""

    VALID_PROVIDERS = ('local', 'openai', 'groq')
    GROQ_LLM_MODELS = ('llama-3.3-70b-versatile', 'qwen/qwen3-32b', 'llama-3.1-8b-instant')
    OPENAI_LLM_MODELS = ('gpt-4o-mini', 'gpt-4.1-mini', 'gpt-4o')

    def __init__(self, state_dir: Path):
        self._path = Path(state_dir).resolve() / 'translation_llm.json'
        self._lock = threading.Lock()

    def _read(self) -> dict:
        if not self._path.is_file():
            return {}
        try:
            data = json.loads(self._path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _openai_key(self, data: dict) -> str:
        env_key = str(
            os.environ.get('OPENAI_API_KEY')
            or os.environ.get('UAV_TRANSLATION_API_KEY')
            or ''
        ).strip()
        if env_key:
            return env_key
        return str(data.get('openai_api_key') or '').strip()

    def update(
        self,
        *,
        provider: str | None = None,
        openai_api_key: str | None = None,
        openai_model: str | None = None,
        groq_model: str | None = None,
    ) -> dict:
        with self._lock:
            current = self._read()
            if provider is not None:
                p = str(provider).strip().lower()
                if p not in self.VALID_PROVIDERS:
                    raise ValueError('Unsupported translation provider')
                current['provider'] = p
            if openai_api_key is not None:
                k = str(openai_api_key).strip()
                if k:
                    current['openai_api_key'] = k
                else:
                    current.pop('openai_api_key', None)
            if openai_model is not None:
                m = str(openai_model).strip()
                if not m or len(m) > 120:
                    raise ValueError('Invalid OpenAI model')
                current['openai_model'] = m
            if groq_model is not None:
                m = str(groq_model).strip()
                if not m or len(m) > 120:
                    raise ValueError('Invalid Groq model')
                current['groq_llm_model'] = m
                current.pop('groq_model', None)
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix('.tmp')
            tmp.write_text(json.dumps(current, ensure_ascii=True, indent=2) + '\n', encoding='utf-8')
            if os.name != 'nt':
                os.chmod(tmp, 0o600)
            os.replace(tmp, self._path)
        return self.status()

    def status(self) -> dict:
        with self._lock:
            data = self._read()
        provider = str(data.get('provider') or 'local').strip().lower()
        if provider not in self.VALID_PROVIDERS:
            provider = 'local'
        openai_key = self._openai_key(data)
        return {
            'translator_provider': provider,
            'openai_configured': bool(openai_key),
            'openai_masked_key': _mask_secret(openai_key),
            'openai_model': str(data.get('openai_model') or 'gpt-4o-mini'),
            'groq_llm_model': str(data.get('groq_llm_model') or data.get('groq_model') or 'llama-3.3-70b-versatile'),
        }

    def build_profile(self, override_provider: str | None = None):
        from uav_downloader.subtitles import engine as subtitle_engine
        from uav_downloader.subtitles.settings import TranslationSettings

        with self._lock:
            data = self._read()
        chosen = str(override_provider or data.get('provider') or 'local').strip().lower()
        if chosen not in self.VALID_PROVIDERS:
            chosen = 'local'
        if chosen == 'local':
            return TranslationSettings(provider='local')
        if chosen == 'openai':
            key = self._openai_key(data)
            if not key:
                raise subtitle_engine.SubtitleError(
                    'OpenAI API key is not configured. Save your sk-... key in Translation settings.'
                )
            model = str(data.get('openai_model') or 'gpt-4o-mini')
            return TranslationSettings(
                provider='openai',
                base_url='https://api.openai.com/v1',
                model=model,
                api_key=key,
                api_key_source='web',
            )
        # chosen == 'groq'
        key = subtitle_engine.groq_api_key()
        if not key:
            raise subtitle_engine.SubtitleError(
                'Groq API key is not configured. Save your gsk_... key in Groq settings.'
            )
        model = str(data.get('groq_llm_model') or data.get('groq_model') or 'llama-3.3-70b-versatile')
        return TranslationSettings(
            provider='groq',
            base_url='https://api.groq.com/openai/v1',
            model=model,
            api_key=key,
            api_key_source='web',
        )


class LibrarySubtitleRunner(ResumableRunner):
    """Single-worker queued background AI subtitle generator for VPS videos."""

    KIND = 'subtitle'
    export_runner = None  # needed to restore a saved "then export" step

    def __init__(self, root: Path, *, notifier=None, history=None, task_store=None, translator_store=None):
        self.root = Path(root).resolve()
        self._notifier = notifier
        self._history = history
        self._init_resume(task_store)
        self._translator_store = translator_store
        self._lock = threading.RLock()
        self._state: dict = {'status': 'idle', 'queued': 0}
        self._queue: list[tuple[Path, str, str, str, str]] = []
        # rel_path -> callbacks to run once that video's subtitle job ends
        # (pipeline steps such as cloud export that need the .srt first).
        self._after_done: dict[str, list] = {}
        self._cancel = self._cancelled = threading.Event()
        self._thread: threading.Thread | None = None

    def _save_item(self, item: tuple) -> dict:
        _video, rel_norm, mode, asr_engine, translator = item
        job = {'path': rel_norm, 'mode': mode, 'asr_engine': asr_engine, 'translator': translator}
        steps = [cb.spec for cb in self._after_done.get(rel_norm, []) if hasattr(cb, 'spec')]
        return {**job, 'export': steps[0]} if steps else job

    def _restore_item(self, saved: dict) -> None:
        path, step = str(saved.get('path') or ''), saved.get('export')
        if path in self._after_done:
            step = None  # two jobs for one video share the step: run it once
        self.start(
            path, str(saved.get('mode') or 'th'),
            asr_engine=str(saved.get('asr_engine') or 'auto'), translator=str(saved.get('translator') or 'auto'),
            on_done=ExportStep(self.export_runner, **step, rel_path=path) if step else None,
        )

    def cancel(self) -> dict:
        with self._lock:
            self._queue.clear()
            self._after_done.clear()  # cancelled pipelines do not export/delete
            self._cancel.set()
            self._current = None
            if self._state.get('status') == 'running':
                self._state['stage'] = 'cancelling'
            self._persist_locked()
            return self.snapshot()

    def snapshot(self) -> dict:
        with self._lock:
            snap = dict(self._state)
            snap['queued'] = len(self._queue)
            return snap

    def start(self, rel_path: str, mode: str, asr_engine: str = 'auto', translator: str = 'auto',
              on_done=None) -> dict:
        if not callable(on_done):
            return self._start(rel_path, mode, asr_engine, translator)
        rel_norm = resolve_safe_path(self.root, rel_path, must_exist=True).relative_to(self.root).as_posix()
        with self._lock:  # register first so a fast job cannot finish before it
            self._after_done.setdefault(rel_norm, []).append(on_done)
        try:
            return self._start(rel_path, mode, asr_engine, translator)
        except Exception:
            with self._lock:
                cbs = self._after_done.get(rel_norm, [])
                if on_done in cbs:
                    cbs.remove(on_done)
                if not cbs:
                    self._after_done.pop(rel_norm, None)
            raise

    def require_translator(self, rel_path: str, mode: str, translator: str = 'auto') -> None:
        """Reject a Thai request that cannot succeed, while the user is still looking.

        Only for direct requests: pipeline steps must still queue, because
        their export runs after the subtitle job ends, even a failed one.
        """
        if mode != 'th' or self._translator_store is None:
            return
        video = resolve_safe_path(self.root, rel_path, must_exist=True)
        if os.path.isfile(video.with_suffix('.th.srt')):  # False, not an error, for over-long names
            return  # an existing track may be reusable without a translator
        self.require_llm_translator(translator, per_job=True)

    def require_llm_translator(self, translator: str = 'auto', *, per_job: bool = False) -> None:
        """Raise ValueError when the chosen translator cannot write Thai.

        ``per_job`` is for the Studio, where a translator can be picked per request.
        """
        if self._translator_store is None:
            return
        from uav_downloader.subtitles import engine as subtitle_engine
        choice = str(translator or 'auto').strip().lower()
        try:
            profile = self._translator_store.build_profile(None if choice == 'auto' else choice)
        except subtitle_engine.SubtitleError as exc:
            raise ValueError(str(exc)) from exc
        if not profile.uses_api:
            if per_job and subtitle_engine.groq_api_key():
                hint = 'Your Groq key is already saved: pick Groq LLM as the translator.'
            else:
                hint = 'Choose OpenAI or Groq in Settings › Translator'
                hint += '.' if per_job else ', or set Subtitles to None.'
            raise ValueError('The local translator cannot write Thai. ' + hint)

    def _run_after_done(self, rel_norm: str) -> None:
        with self._lock:
            callbacks = self._after_done.pop(rel_norm, [])
        for cb in callbacks:
            try:
                cb()
            except Exception:
                pass

    def _start(self, rel_path: str, mode: str, asr_engine: str = 'auto', translator: str = 'auto') -> dict:
        if mode not in {'th', 'ja', 'en', 'zh', 'all'}:
            raise ValueError('Unsupported subtitle language')
        engine_choice = str(asr_engine or 'auto').strip().lower()
        if engine_choice not in {'auto', 'local', 'groq'}:
            raise ValueError('Unsupported ASR engine')
        tx_choice = str(translator or 'auto').strip().lower()
        if tx_choice not in {'auto', 'local', 'openai', 'groq'}:
            raise ValueError('Unsupported translation provider')
        video = resolve_safe_path(self.root, rel_path, must_exist=True)
        if video.suffix.lower() not in VIDEO_EXTENSIONS:
            raise ValueError('Subtitles can only be generated for video files')
        rel_norm = video.relative_to(self.root).as_posix()

        with self._lock:
            if self._state.get('status') == 'running' or self._paused or self._worker_busy_locked():
                if (
                    self._state.get('status') == 'running'
                    and self._state.get('path') == rel_norm
                    and self._state.get('mode') == mode
                    and self._state.get('asr_engine', 'auto') == engine_choice
                    and self._state.get('translator', 'auto') == tx_choice
                ) or any(
                    p == rel_norm and m == mode and e == engine_choice and t == tx_choice
                    for _, p, m, e, t in self._queue
                ):
                    return self.snapshot()
                self._queue.append((video, rel_norm, mode, engine_choice, tx_choice))
                self._persist_locked()
                return self.snapshot()
            self._start_locked((video, rel_norm, mode, engine_choice, tx_choice))
            return self.snapshot()

    def _start_locked(self, item: tuple) -> None:
        video, rel_norm, mode, engine_choice, tx_choice = item
        self._cancel.clear()
        self._current = item
        self._state = {
            'status': 'running',
            'path': rel_norm,
            'mode': mode,
            'asr_engine': engine_choice,
            'translator': tx_choice,
            'stage': 'queued',
            'percent': 0,
            'started_at': int(time.time()),
            'error': '',
        }
        self._persist_locked()
        self._thread = threading.Thread(
            target=self._worker,
            args=(video, rel_norm, mode, engine_choice, tx_choice),
            daemon=True,
            name='uav-web-subtitle',
        )
        self._worker_thread = self._thread
        self._thread.start()

    def _worker(self, first_video: Path, first_rel: str, first_mode: str, first_engine: str, first_tx: str) -> None:
        current: tuple[Path, str, str, str, str] | None = (first_video, first_rel, first_mode, first_engine, first_tx)
        while current is not None:
            video, rel_norm, mode, engine_choice, tx_choice = current
            try:
                self._run_one(video, rel_norm, mode, engine_choice, tx_choice)
            except Exception as exc:  # never let the worker die with status 'running'
                ref = log_failure(_log, 'library worker crashed', exc)
                with self._lock:
                    self._state['status'] = 'failed'
                    self._state['stage'] = 'failed'
                    self._state['error'] = f'Internal error ({type(exc).__name__}, ref {ref})'
            if self._closing.is_set():
                return  # stopping: restore() repeats this job with its follow-up steps
            self._run_after_done(rel_norm)
            with self._lock:
                if self._finish_locked():
                    next_item = self._next_locked()
                    self._state = {
                        'status': 'running',
                        'path': next_item[1],
                        'mode': next_item[2],
                        'asr_engine': next_item[3],
                        'translator': next_item[4],
                        'stage': 'queued',
                        'percent': 0,
                        'started_at': int(time.time()),
                        'error': '',
                    }
                    current = next_item
                else:
                    current = None
                    self._worker_thread = None  # decided to exit, under the lock
                self._persist_locked()

    def _run_one(self, video: Path, rel_norm: str, mode: str, asr_engine: str = 'auto', translator: str = 'auto') -> None:
        from uav_downloader.subtitles import engine as subtitle_engine

        def on_progress(stage: str, percent: int | None) -> None:
            with self._lock:
                self._state['stage'] = str(stage or '')
                if percent is not None:
                    self._state['percent'] = int(percent)

        def on_live_translation(info: dict) -> None:
            with self._lock:
                self._state['cues_done'] = int(info.get('cues_done') or 0)
                self._state['cues_total'] = int(info.get('cues_total') or 0)
                self._state['eta'] = str(info.get('eta') or '')
                self._state['preview'] = list(info.get('preview') or [])[-2:]

        prev_hook = getattr(subtitle_engine._translation_provider_state, 'live_hook', None)
        subtitle_engine._translation_provider_state.live_hook = on_live_translation
        try:
            tx_ctx = (
                subtitle_engine._translation_profile_scope(
                    self._translator_store.build_profile(None if translator == 'auto' else translator)
                )
                if self._translator_store is not None
                else nullcontext()
            )
            with subtitle_engine._asr_engine_scope(None if asr_engine == 'auto' else asr_engine), tx_ctx:
                result = subtitle_engine.generate_subtitles(
                    str(video),
                    mode=mode,
                    progress_callback=on_progress,
                    cancel_check=self._cancel.is_set,
                    # pass it explicitly: generate_subtitles opens its own ASR scope
                    asr_engine=None if asr_engine == 'auto' else asr_engine,
                )
            with self._lock:
                self._state.update({
                    'status': 'completed',
                    'stage': 'done',
                    'percent': 100,
                    'eta': '',
                    'generated': [
                        Path(p).relative_to(self.root).as_posix()
                        for p in result.generated
                        if Path(p).resolve().is_relative_to(self.root)
                    ],
                    'finished_at': int(time.time()),
                })
            if self._notifier:
                self._notifier.notify('completed', f'AI Subtitle ({mode}) completed', rel_norm)
            if self._history:
                self._history.record('subtitle', 'completed', rel_norm, detail=f'lang={mode}')
        except Exception as exc:
            if self._stopping():
                return
            cancelled = self._cancel.is_set()
            with self._lock:
                self._state.update({
                    'status': 'cancelled' if cancelled else 'failed',
                    'error': 'Cancelled by user' if cancelled else public_error(exc, 'Subtitle generation failed'),
                    'finished_at': int(time.time()),
                })
            if not cancelled:
                log_failure(_log, f'AI Subtitle ({mode}) failed', exc, traceback=False)
            if self._notifier and not cancelled:
                self._notifier.notify('failed', f'AI Subtitle ({mode}) failed', f'{rel_norm}: {public_error(exc, type(exc).__name__)}')
            if self._history:
                self._history.record(
                    'subtitle', 'cancelled' if cancelled else 'failed', rel_norm,
                    detail='Cancelled by user' if cancelled else public_error(exc, type(exc).__name__, limit=200),
                )
        finally:
            subtitle_engine._translation_provider_state.live_hook = prev_hook
