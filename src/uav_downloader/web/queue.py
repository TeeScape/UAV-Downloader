"""Bounded, persistent single-worker queue with conservative storage handling."""
from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import re
import shutil
import threading
import time
from urllib.parse import parse_qs, urlsplit, urlunsplit
import uuid

from uav_downloader import sites
from uav_downloader.core.storage import StorageWriteError
from uav_downloader.core.video_identity import MISSAV_VIDEO_HOSTS
from .download_errors import download_reason
from .drive_target import picked_target
from .errors import get_logger, log_failure, public_error
from . import rapidgator
from .library import VIDEO_EXTENSIONS, XHAMSTER_ID

_log = get_logger('web.queue')

MAX_JOBS = 1000
MAX_STATE_BYTES = 2 * 1024 * 1024
MAX_SCHEDULE_AHEAD = 7 * 24 * 3600
# Job settings restored from queue.json (start_at is restored separately).
_PERSISTED_SETTINGS = (
    'url', 'resolution', 'max_workers', 'speed_limit_mib', 'organize_by_actress',
    'subtitle_mode', 'auto_enhance', 'auto_mux', 'auto_export', 'delete_after_export',
    'export_folder',
)
TERMINAL = {'completed', 'failed', 'cancelled', 'interrupted'}
CLEARABLE = {'completed', 'cancelled'}
STATUSES = TERMINAL | {'pending', 'running', 'cancelling'}
QUALITIES = {'highest', 'lowest', '1080', '720', '480', '360'}
STORAGE_STOP = 'Storage I/O failed; check the disk, then explicitly resume'
AUTO_RETRY_DELAYS: tuple[float, ...] = (120.0, 300.0, 900.0, 1800.0, 3600.0)
DISK_FLOOR_GB = 10.0
DISK_RECHECK_SECONDS = 60.0


_VIDEO_CODE_RE = re.compile(r'(?<![a-z0-9])(fc2-ppv-\d{5,8}|[a-z]{2,8}-\d{2,6})(?![a-z0-9])', re.IGNORECASE)


_XHAMSTER_RE = re.compile(r'https://(?:www\.)?xhamster\.com/', re.IGNORECASE)
_XHAMSTER_ID_RE = re.compile(r'(?:^|[/-])(xh[A-Za-z0-9]{4,12}|\d{4,12})/?$')
# Its files end with the ID, also when a long title was cut.
_XHAMSTER_FILE_RE = re.compile(rf'[ _]({XHAMSTER_ID})(?=\.[^ ]*$)')
_XHAMSTER_OLD_FILE_RE = re.compile(r'[ _](\d{5,12})(?=\.[^ ]*$)')

# Short outputs this app names itself: owning a clip is not owning the film.
_CLIP_RE = re.compile(r'\.(trim|preview\d+s|clip\d+s-\d+s)(?=[._])', re.IGNORECASE)
# MissAV and 123AV serve one video under many paths: /dm26/th/CODE, /en/CODE, /CODE.
_SITE_PREFIX_RE = re.compile(r'^(?:/dm\d+|/[a-z]{2}(?:-[a-z]{2})?)+(?=/)', re.IGNORECASE)


def _norm_url(url: str) -> str:
    """The same video gives the same text, whatever its mirror, language or /dmNN/ prefix."""
    try:
        p = urlsplit(str(url or '').strip())
        host = (p.hostname or '').lower().removeprefix('www.')
        path = p.path.rstrip('/') or '/'
        if host in MISSAV_VIDEO_HOSTS or host == '123av.com':
            path = _SITE_PREFIX_RE.sub('', path).lower()
            host = host if host == '123av.com' else 'missav'
        elif host == 'xhamster.com':  # the ID alone names the video; the title in front can change
            path = '/videos/' + path.rsplit('/', 1)[-1].rsplit('-', 1)[-1]
        q = f'?{p.query}' if p.query else ''
        return f'{p.scheme.lower()}://{host}{path}{q}'
    except Exception:
        return str(url or '').strip().lower().rstrip('/')


def extract_video_code(text: str) -> str:
    m = _VIDEO_CODE_RE.search(str(text or ''))
    return m.group(1).lower() if m else ''


def video_key(text: str) -> tuple[str, bool] | None:
    """``(code, uncensored)``: the uncensored release is another video, not a duplicate.

    Only ``CODE-uncensored…`` counts; the word is also common inside titles.
    An xHamster address gives its ID: 'top-10' or 'part-12' in the title is no film code.
    """
    if _XHAMSTER_RE.match(str(text or '')):
        m = _XHAMSTER_ID_RE.search(urlsplit(str(text)).path)
        return (m.group(1), False) if m else None
    code = extract_video_code(text)
    return (code, f'{code}-uncensored' in str(text).lower()) if code else None


def owned_keys(file_name: str) -> list[tuple[str, bool]]:
    """Every ``video_key`` a saved film may be asked for by; none for a clip or preview cut from one."""
    if _CLIP_RE.search(file_name):
        return []
    m = _XHAMSTER_FILE_RE.search(file_name)
    if m:
        return [(m.group(1), False)]
    # Older xHamster videos have only digits. 'Top-10 best moments 1234567.mp4' may be that or a
    # film with the code top-10: the name does not tell, so it counts as both.
    m = _XHAMSTER_OLD_FILE_RE.search(file_name)
    return [key for key in (video_key(file_name), (m.group(1), False) if m else None) if key]


def _film_and_site(url: str) -> tuple[tuple[str, bool] | None, str]:
    """The film an address is for, and its site. No film for Rapidgator: a film can come in several files."""
    site = urlsplit(_norm_url(url)).hostname or ''
    return None if site in rapidgator.HOSTS else video_key(url), site


def _scan_existing_videos(root: Path) -> tuple[dict[str, str], dict[tuple[str, bool], str]]:
    """Return ``(url_to_rel, key_to_rel)`` for existing video files under ``root``."""
    url_to_rel: dict[str, str] = {}
    key_to_rel: dict[tuple[str, bool], str] = {}
    root_res = Path(root).resolve()
    if not root_res.is_dir():
        return url_to_rel, key_to_rel
    for dirpath, dirnames, filenames in os.walk(root_res, followlinks=False):
        dirnames[:] = [d for d in dirnames if not d.startswith('.')]
        cur = Path(dirpath)
        videos_by_stem: dict[str, Path] = {}
        for fn in filenames:
            if fn.startswith('.'):
                continue
            fp = cur / fn
            if fp.is_symlink():
                continue
            if fp.suffix.lower() in VIDEO_EXTENSIONS:
                rel = fp.relative_to(root_res).as_posix()
                videos_by_stem[fp.stem] = fp
                for key in owned_keys(fn):
                    key_to_rel.setdefault(key, rel)
        for fn in filenames:
            if not fn.endswith('.info.json') or fn.startswith('.'):
                continue
            stem = fn[:-len('.info.json')]
            vpath = videos_by_stem.get(stem)
            if vpath is None:
                continue
            try:
                info = json.loads((cur / fn).read_text(encoding='utf-8'))
            except Exception:
                continue
            u = info.get('url') if isinstance(info, dict) else None
            if isinstance(u, str) and u.strip():
                url_to_rel.setdefault(_norm_url(u), vpath.relative_to(root_res).as_posix())
    return url_to_rel, key_to_rel


def _parse_retry_delays() -> tuple[float, ...]:
    raw = os.environ.get('UAV_AUTO_RETRY_DELAYS', '').strip()
    if not raw:
        return AUTO_RETRY_DELAYS
    if raw.lower() in {'0', 'off', 'none', 'false'}:
        return ()
    out: list[float] = []
    for part in raw.split(','):
        part = part.strip()
        if not part:
            continue
        try:
            val = float(part)
        except ValueError:
            continue
        if math.isfinite(val) and val > 0:
            out.append(val)
    return tuple(out) if out else AUTO_RETRY_DELAYS


def _parse_disk_floor() -> int:
    """Free-space floor in bytes below which no new download starts (0 disables)."""
    raw = os.environ.get('UAV_DISK_FLOOR_GB', '').strip()
    try:
        gb = float(raw) if raw else DISK_FLOOR_GB
    except ValueError:
        gb = DISK_FLOOR_GB
    if not math.isfinite(gb) or gb < 0:
        gb = DISK_FLOOR_GB
    return int(gb * 1024 ** 3)


def _fmt_retry_delay(seconds: float) -> str:
    sec = max(1, int(round(seconds)))
    if sec >= 3600 and sec % 3600 == 0:
        return f'{sec // 3600}h'
    if sec >= 60:
        m, s = divmod(sec, 60)
        return f'{m}m {s}s' if s else f'{m}m'
    return f'{sec}s'


_AUTO_ENHANCE_MODES = frozenset({
    'none', 'demosaic_hq', 'demosaic_fast', 'demosaic_ultra',
    'upscale_anime_2x', 'upscale_cinema_1080p',
})
_AUTO_MUX_MODES = frozenset({'none', 'softsub', 'hardsub'})
_AUTO_EXPORT_DESTS = frozenset({'none', 'gdrive', 'pikpak', 'both'})


# Language addresses (th.xhamster.com) and the site's other names serve the same videos by the same ID.
_XHAMSTER_HOST_RE = re.compile(r'(?:[a-z]{2,3}\.)?xhamster(?:\d{0,2}\.com|\.desi)')


def clean_video_url(url: str) -> str:
    """The address without what a browser or a share button adds to it (?utm_…, #t=…).

    Hanime1 names its videos with ?v=, which stays. Huangguo is left alone: ?ep=2 there means
    another episode, so dropping it could download the wrong one. Anything else odd about the
    address is left for validate_job to refuse.
    """
    try:
        p = urlsplit(url)
        host = p.hostname or ''
        if host in {'huangguoai.com', 'www.huangguoai.com'}:
            return url
        netloc, query = p.netloc, ''
        if host in {'hanime1.me', 'www.hanime1.me'}:
            ids = parse_qs(p.query, keep_blank_values=True).get('v', [])
            query = f'v={ids[0]}' if len(ids) == 1 and re.fullmatch(r'[0-9]+', ids[0]) else p.query
        elif netloc.lower() == host and _XHAMSTER_HOST_RE.fullmatch(host):  # no port or user name
            netloc = 'xhamster.com'
        return urlunsplit((p.scheme, netloc, p.path, query, ''))
    except ValueError:
        return url


class BadLink(ValueError):
    """One link cannot be downloaded; the rest of its list still can."""


def validate_job(raw):
    allowed = {
        'url', 'resolution', 'max_workers', 'speed_limit_mib', 'organize_by_actress',
        'subtitle_mode', 'auto_enhance', 'auto_mux', 'auto_export', 'delete_after_export',
        'export_folder', 'start_at',
    }
    if not isinstance(raw, dict) or set(raw) - allowed:
        raise ValueError('Unknown job settings')
    url = raw.get('url')
    if not isinstance(url, str) or not 1 <= len(url) <= 2048 or any(ord(c) < 33 for c in url):
        raise BadLink('Invalid URL')
    from . import rapidgator as _rg
    is_rapidgator = _rg.file_id_from_url(url) is not None
    if not is_rapidgator:
        url = clean_video_url(url)
    try:
        parsed = urlsplit(url)
        canonical = (not any(piece in {'.', '..'} for piece in parsed.path.split('/'))
                     and '\\' not in url and '%' not in parsed.path
                     and '//' not in parsed.path)
        if parsed.query:
            query = parse_qs(parsed.query, keep_blank_values=True)
            canonical = canonical and parsed.hostname in {'hanime1.me', 'www.hanime1.me'}
            canonical = canonical and set(query) == {'v'} and len(query['v']) == 1
            canonical = canonical and bool(re.fullmatch(r'[0-9]+', query['v'][0]))
        safe = (parsed.scheme == 'https' and not parsed.username and not parsed.password
                and parsed.port in (None, 443) and not parsed.fragment and canonical)
        cls = sites.validate_url(url) if safe else None
        # Restrict this initial remote-control surface to the maintained adapters.
        allowed = cls in sites.FEATURED_SITE_CLASSES
        host = parsed.hostname or ''
        host_allowed = host in MISSAV_VIDEO_HOSTS or host in (
            'jable.tv', 'fs1.app', 'jablet.com', 'jablet.tv',
            'supjav.com', 'www.supjav.com',
            '123av.com', 'www.123av.com',
            'hanime1.me', 'www.hanime1.me',
            'huangguoai.com', 'www.huangguoai.com',
            'xhamster.com', 'www.xhamster.com')
    except (ValueError, TypeError):
        allowed = host_allowed = False
    if not is_rapidgator and (not allowed or not host_allowed):
        raise BadLink('Only supported HTTPS video URLs are accepted')
    resolution = raw.get('resolution', 'highest')
    workers = raw.get('max_workers', 4)
    limit = raw.get('speed_limit_mib', 0)
    organize = raw.get('organize_by_actress', False)
    subtitle_mode = raw.get('subtitle_mode', 'none')
    auto_enhance = raw.get('auto_enhance', 'none')
    auto_mux = raw.get('auto_mux', 'none')
    auto_export = raw.get('auto_export', 'none')
    delete_after_export = raw.get('delete_after_export', False)
    start_at = raw.get('start_at', 0)
    if type(start_at) not in (int, float) or not math.isfinite(start_at) or start_at < 0:
        raise ValueError('Invalid start time')
    if start_at and start_at > time.time() + MAX_SCHEDULE_AHEAD:
        raise ValueError('Start time must be within 7 days')
    if start_at <= time.time():
        start_at = 0
    if (not isinstance(resolution, str) or resolution not in QUALITIES
            or type(workers) is not int or not 1 <= workers <= 16
            or type(limit) not in (float, int) or not 0 <= limit <= 1024
            or not math.isfinite(limit)
            or type(organize) is not bool
            or not isinstance(subtitle_mode, str)
            or subtitle_mode not in {'none', 'ja', 'en', 'zh', 'th', 'all'}
            or not isinstance(auto_enhance, str) or auto_enhance not in _AUTO_ENHANCE_MODES
            or not isinstance(auto_mux, str) or auto_mux not in _AUTO_MUX_MODES
            or not isinstance(auto_export, str) or auto_export not in _AUTO_EXPORT_DESTS
            or type(delete_after_export) is not bool):
        raise ValueError('Invalid quality, worker count or speed limit')
    export_folder = picked_target(raw.get('export_folder', ''), auto_export)
    return {'url': url, 'resolution': resolution, 'max_workers': workers,
            'speed_limit_mib': float(limit), 'organize_by_actress': organize,
            'subtitle_mode': subtitle_mode,
            'auto_enhance': auto_enhance,
            'auto_mux': auto_mux,
            'auto_export': auto_export,
            'delete_after_export': delete_after_export,
            'export_folder': export_folder,
            'start_at': float(start_at)}


# Set by the web server: returns a context manager that applies the web UI's
# translator (and ASR) settings around generate_subtitles.
SUBTITLE_SCOPE = None


def _subtitle_scope():
    from contextlib import nullcontext
    return SUBTITLE_SCOPE() if SUBTITLE_SCOPE is not None else nullcontext()


def _subtitles_after_download(video_path, job, cancel, progress, **extra):
    """The video is already saved, so a subtitle failure is a warning, not a failed download."""
    from uav_downloader.subtitles import engine as subtitle_engine
    progress(0, 100, 0, 'subtitle')
    try:
        with _subtitle_scope():
            subtitle_engine.generate_subtitles(
                video_path, mode=job['subtitle_mode'],
                progress_callback=lambda _stage, pct: progress(0 if pct is None else pct, 100, 0, 'subtitle'),
                cancel_check=cancel.is_set, **extra)
    except (StorageWriteError, subtitle_engine.SubtitleCancelled):
        raise
    except Exception as exc:
        if cancel.is_set():
            raise
        ref = log_failure(_log, f"Download {job.get('id', '?')}: subtitles failed", exc, traceback=False)
        # Only the engine's own messages are written for users; others may quote URLs.
        reason = (public_error(exc, type(exc).__name__, limit=200)
                  if isinstance(exc, subtitle_engine.SubtitleError) else type(exc).__name__)
        progress(0, 0, 0, f'warning:{reason} (ref {ref})')
        progress(100, 100, 0, 'subtitle')  # the job is done; do not leave a part-filled bar


def run_download(job, root, cancel, progress):
    """Use the existing adapters, TLS sharing, cancellation and I/O safeguards."""
    from . import rapidgator as _rg
    if _rg.file_id_from_url(job['url']):
        ok = _rg.run_download(job, root, cancel, progress)
        out = job.get('_rg_output')
        if (ok and out and job.get('subtitle_mode', 'none') != 'none'
                and Path(out).suffix.lower() in _rg.VIDEO_EXTS):
            _subtitles_after_download(out, job, cancel, progress)
        return ok
    from uav_downloader.sites import base
    base.speed_limiter.set_limit(job['speed_limit_mib'])
    finished = threading.Event()
    monitor = None
    try:
        site = sites.CreateSite(job['url'], str(root), silence=True,
                                max_workers=job['max_workers'], resolution=job['resolution'],
                                organize_by_actress=job.get('organize_by_actress', False))
        # Adapters catch their own error while resolving the page and keep it here; without it
        # every blocked, removed or timed-out video looked the same.
        cause = getattr(site, '_last_error', None)
        if isinstance(cause, StorageWriteError):
            raise cause
        if site is None or not site.is_url_vaildate():
            raise cause if isinstance(cause, Exception) else ValueError('Video resolution failed')
        if hasattr(site, 'actresses') and site.actresses():
            job['actresses'] = list(site.actresses())
        # Defense in depth if a future adapter weakens its URL/identifier validator.
        for name in ('_dest_folder', '_temp_folder'):
            path = getattr(site, name, None)
            if not path or not Path(path).resolve().is_relative_to(Path(root).resolve()):
                raise ValueError('Adapter destination escaped configured download root')
        site._progress_callback = lambda done, total, speed: progress(
            done, total, speed, getattr(site, '_progress_unit', 'segments'))

        def watch_cancel():
            while not finished.wait(.1):
                if cancel.is_set():
                    site.cancel_download(cleanup=False)
                    return

        monitor = threading.Thread(target=watch_cancel, daemon=True)
        monitor.start()
        if cancel.is_set():
            return False
        ok = bool(site.start_download()) and not cancel.is_set()
        if ok:
            video_path = site._get_video_savename()
            try:
                rel_out = Path(video_path).resolve().relative_to(Path(root).resolve()).as_posix()
                progress(100, 100, 0, f'output:{rel_out}')
            except ValueError:
                pass
        if ok and job.get('subtitle_mode', 'none') != 'none':
            _subtitles_after_download(
                site._get_video_savename(), job, cancel, progress,
                source_subtitle_evidence=site.source_subtitle_evidence())
        return ok
    finally:
        finished.set()
        if monitor is not None:
            monitor.join(timeout=1)
        base.speed_limiter.set_limit(0)


class QueueManager:
    def __init__(self, root, state_dir, runner=None, autostart=True, retry_delays=None, on_job_complete=None,
                 disk_floor_bytes=None, free_space=None, on_disk_wait=None, on_halt=None, on_give_up=None):
        self.root = Path(root).resolve()
        self.state_dir = Path(state_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.state_dir / 'queue.json'
        self._condition = threading.Condition(threading.RLock())
        self._runner = runner or run_download
        self._retry_delays = tuple(retry_delays) if retry_delays is not None else _parse_retry_delays()
        self._on_job_complete = on_job_complete
        self._disk_floor = _parse_disk_floor() if disk_floor_bytes is None else max(0, int(disk_floor_bytes))
        self._free_space = free_space or (lambda: shutil.disk_usage(self.root).free)
        self._on_disk_wait = on_disk_wait
        self.find_in_cloud = lambda url: ''  # url -> Drive path when it was already exported
        self._on_halt = on_halt  # called once each time the queue stops on a storage failure
        self._on_give_up = on_give_up  # (job, reason) once no auto-retry is left
        self._halt_alerted = False
        self._disk_wait = None  # {'free_bytes', 'floor_bytes'} while new starts are held
        self._jobs = []
        self._halted = False
        self._closed = False
        self._cancel = threading.Event()
        self._active = None
        self._thread = None
        self._load()
        if autostart:
            self.start()

    def start(self):
        with self._condition:
            if self._closed:
                raise ValueError('Queue is closed')
            if self._thread is not None:
                return
            self._thread = threading.Thread(target=self._work, daemon=True, name='uav-web-download')
            self._thread.start()

    def _load(self):
        if not self.path.exists():
            return
        try:
            if self.path.stat().st_size > MAX_STATE_BYTES:
                raise ValueError('State is too large')
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if (not isinstance(data, dict) or data.get('version') != 1
                    or not isinstance(data.get('jobs'), list)
                    or len(data['jobs']) > MAX_JOBS or type(data.get('halted')) is not bool):
                raise ValueError('Invalid queue state')
            seen = set()
            for saved in data['jobs']:
                settings = validate_job({k: saved[k] for k in _PERSISTED_SETTINGS if k in saved})
                identity = str(uuid.UUID(saved['id']))
                if identity in seen or saved['status'] not in STATUSES:
                    raise ValueError('Invalid queue identity/status')
                seen.add(identity)
                job = self._new_job(settings, identity)
                job['status'] = ('interrupted' if saved['status'] in {'running', 'cancelling'}
                                 else saved['status'])
                job['logs'] = [job['status']]
                sa = saved.get('start_at', 0)
                if (job['status'] == 'pending' and type(sa) in (int, float)
                        and math.isfinite(sa) and sa > time.time()):
                    job['start_at'] = float(sa)
                    job['logs'] = ['scheduled']
                # v1 already stored logs. Recover this actionable, fixed
                # terminal reason only; never replay arbitrary saved text.
                logs = saved.get('logs')
                if (saved['status'] in {'failed', 'interrupted'} and isinstance(logs, list)
                        and logs[-1:] == [STORAGE_STOP]):
                    job['status'] = 'failed'
                    job['logs'] = [STORAGE_STOP]
                elif job['status'] == 'failed':
                    rc = saved.get('retry_count', 0)
                    nra = saved.get('next_retry_at', 0)
                    if type(rc) is int and rc >= 0:
                        job['retry_count'] = rc
                    if type(nra) in (int, float) and math.isfinite(nra) and nra > 0:
                        job['next_retry_at'] = float(nra)
                self._jobs.append(job)
            self._halted = data['halted']
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise ValueError('Queue state is invalid; preserve it and restore a valid backup') from exc

    def _new_job(self, settings, identity=None):
        return {**settings, 'id': identity or str(uuid.uuid4()), 'status': 'pending',
                'done': 0, 'total': 0, 'speed_bps': 0, 'unit': 'preparing',
                'retry_count': 0, 'max_retries': len(self._retry_delays), 'next_retry_at': 0,
                'logs': ['scheduled' if settings.get('start_at') else 'queued']}

    def _save(self):
        payload = json.dumps({'version': 1, 'halted': self._halted,
                              'jobs': self._jobs}, ensure_ascii=True).encode('utf-8')
        if len(payload) > MAX_STATE_BYTES:
            raise ValueError('Queue state limit reached; clear finished jobs')
        temp = self.path.with_suffix('.tmp')
        try:
            descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, 'wb') as stream:
                written = stream.write(payload)
                if written != len(payload):
                    raise OSError('Short state write')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self.path)
        except OSError as exc:
            self._mark_halted()
            self._cancel.set()
            raise StorageWriteError(self.path, exc) from exc

    def snapshot(self):
        with self._condition:
            return {'jobs': self._client_rows(self._jobs), 'halted': self._halted,
                    'worker_limit': 1,
                    'disk_wait': dict(self._disk_wait) if self._disk_wait else None}

    @staticmethod
    def _client_rows(jobs):
        # The validated job model contains scalars and one list of strings.
        # Detach both levels without a recursive deepcopy on every UI poll
        # while the worker's progress lock is held.
        return [{**job, 'logs': job['logs'].copy()} for job in jobs]

    def add(self, batch):
        added, _dups = self.add_checked(batch, skip_duplicates=False)
        return added

    def add_checked(self, batch, *, skip_duplicates: bool = True, allow_cloud: bool = False):
        if not isinstance(batch, list) or not 1 <= len(batch) <= 100:
            raise ValueError('Provide 1 to 100 jobs')
        validated, refused = [], []
        for raw in batch:
            try:
                validated.append(validate_job(raw))
            except BadLink as exc:
                if not skip_duplicates or len(batch) == 1 or not isinstance(raw['url'], str):
                    raise
                refused.append({'url': raw['url'], 'reason': f"{exc}: {raw['url'][:200]}", 'cloud': False})
        url_to_rel, key_to_rel = _scan_existing_videos(self.root) if skip_duplicates else ({}, {})
        with self._condition:
            existing_jobs: dict[str, str] = {}
            # The same film from another site. A job that failed is left out: another site is the way around it.
            # Two addresses on one site are two videos (jable: xyz-123 and xyz-123-c).
            coming: dict[tuple[str, bool], tuple[str, str]] = {}
            ended: dict[str, list] = {}  # gave up, cancelled or interrupted: a new job replaces them
            if skip_duplicates:
                for j in self._jobs:
                    key = _norm_url(j['url'])
                    if j['status'] == 'failed' and j.get('next_retry_at', 0) > 0:
                        existing_jobs.setdefault(key, 'waiting to retry; press Retry to start now')
                    elif j['status'] in {'failed', 'cancelled', 'interrupted'}:
                        ended.setdefault(key, []).append(j['id'])
                    else:
                        existing_jobs.setdefault(key, j['status'])
                        film, site = _film_and_site(j['url'])
                        if film and j['status'] in {'pending', 'running'}:
                            coming.setdefault(film, (site, f"Already in queue ({j['status']}) from {urlsplit(j['url']).hostname}"))
            seen_batch: set[str] = set()
            to_add = []
            duplicates = refused
            for settings in validated:
                u = settings['url']
                nu = _norm_url(u)
                dup_reason = None
                in_cloud = ''
                film, site = _film_and_site(u)
                if skip_duplicates:
                    if nu in seen_batch:
                        dup_reason = f'Duplicate URL in batch: {u}'
                    elif nu in existing_jobs:
                        dup_reason = f'Already in queue ({existing_jobs[nu]}): {u}'
                    elif nu in url_to_rel:
                        dup_reason = f'Duplicate file on disk: {url_to_rel[nu]}'
                    else:
                        key = video_key(u)
                        if key in key_to_rel:
                            dup_reason = f'Duplicate file ({key[0] if _XHAMSTER_RE.match(u) else key[0].upper()}): {key_to_rel[key]}'
                        elif film in coming and coming[film][0] != site:
                            dup_reason = f'{coming[film][1]}: {u}'
                        elif not allow_cloud:
                            in_cloud = self.find_in_cloud(u)
                            if in_cloud:
                                dup_reason = f'Already on Google Drive: {in_cloud}'
                if dup_reason is not None:
                    duplicates.append({'url': u, 'reason': dup_reason, 'cloud': bool(in_cloud)})
                    continue
                seen_batch.add(nu)
                if film:
                    coming.setdefault(film, (site, f'Same video as {urlsplit(u).hostname} in this list'))
                to_add.append(settings)
            replaced = {i for settings in to_add for i in ended.get(_norm_url(settings['url']), ())}
            before = self._jobs
            kept = [j for j in before if j['id'] not in replaced]
            if self._closed or len(kept) + len(to_add) > MAX_JOBS:
                raise ValueError('Queue is closed or full; clear finished jobs')
            jobs = [self._new_job(settings) for settings in to_add]
            if jobs:
                self._jobs = kept + jobs
                try:
                    self._save()
                except Exception:
                    self._jobs = before
                    raise
                self._condition.notify_all()
            return self._client_rows(jobs), duplicates

    def _find(self, identity):
        for job in self._jobs:
            if job['id'] == identity:
                return job
        raise KeyError(identity)

    def cancel(self, identity):
        with self._condition:
            job = self._find(identity)
            if job['status'] == 'pending':
                job['next_retry_at'] = 0
                self._event(job, 'cancelled')
            elif job['status'] in {'running', 'cancelling'}:
                job['next_retry_at'] = 0
                self._event(job, 'cancelling')
                self._cancel.set()
            elif job['status'] == 'failed' and job.get('next_retry_at', 0) > 0:
                job['next_retry_at'] = 0
                job['logs'] = (job['logs'] + ['Auto-retry cancelled by user'])[-30:]
            self._save()
            self._condition.notify_all()

    def retry(self, identity):
        with self._condition:
            job = self._find(identity)
            if job['status'] not in TERMINAL:
                raise ValueError('Only finished or interrupted jobs can retry')
            self._event(job, 'pending')
            job.update(done=0, total=0, speed_bps=0, unit='preparing', retry_count=0, next_retry_at=0, start_at=0)
            self._save()
            self._condition.notify_all()

    def start_now(self, identity):
        with self._condition:
            job = self._find(identity)
            if job['status'] != 'pending' or not job.get('start_at'):
                raise ValueError('Only scheduled jobs can start now')
            job['start_at'] = 0
            job['logs'] = (job['logs'] + ['Schedule skipped; starting now'])[-30:]
            self._save()
            self._condition.notify_all()

    def clear(self):
        with self._condition:
            self._jobs = [job for job in self._jobs if job['status'] not in CLEARABLE]
            self._save()

    def clear_failed(self):
        with self._condition:
            self._jobs = [job for job in self._jobs if job['status'] not in {'failed', 'interrupted'}]
            self._save()

    def remove(self, identity):
        with self._condition:
            job = self._find(identity)
            if job['status'] not in TERMINAL:
                raise ValueError('Cancel active job before removing')
            self._jobs = [j for j in self._jobs if j['id'] != identity]
            self._save()

    def _mark_halted(self):
        """Stop new starts after a storage failure and alert once per halt."""
        with self._condition:
            self._halted = True
            if self._halt_alerted:
                return
            self._halt_alerted = True
            callback = self._on_halt
        _log.error('Download queue halted: state storage failed (resume it from the UI once fixed)')
        if callback is not None:
            try:
                callback()
            except Exception:  # an alert must never break the storage-failure path
                pass

    def resume(self):
        with self._condition:
            self._halted = False
            self._halt_alerted = False
            self._save()
            self._condition.notify_all()

    @staticmethod
    def _event(job, status, detail=None):
        job['status'] = status
        job['logs'] = (job['logs'] + [detail or status])[-30:]
        job['speed_bps'] = 0

    def _progress(self, job, done, total, speed, unit):
        with self._condition:
            if isinstance(unit, str) and unit.startswith('output:'):
                job['output_path'] = unit[7:]
                return
            if isinstance(unit, str) and unit.startswith('warning:'):
                self._subtitle_error = unit[8:]
                job['logs'] = (job['logs'] + ['Subtitles failed: ' + unit[8:]])[-30:]
                return
            values = (done, total, speed)
            if all(type(value) in (int, float) and math.isfinite(value) and value >= 0
                   for value in values):
                job.update(done=min(done, 10**16), total=min(total, 10**16),
                           speed_bps=min(speed, 10**12),
                           unit=unit if unit in {'bytes', 'segments', 'preparing', 'postprocess', 'subtitle'} else 'segments')

    def _saved_file(self, job):
        """Return (path under the root, bytes) of a finished job, or (URL, 0)."""
        rel_path = str(job.get('output_path') or '')
        try:
            if rel_path:
                return rel_path, (Path(self.root) / rel_path).stat().st_size
        except OSError:
            pass
        return rel_path or job.get('url', ''), 0

    def _promote_due_retries_locked(self):
        now = time.time()
        changed = False
        for job in self._jobs:
            due = job.get('next_retry_at', 0)
            if job['status'] == 'failed' and due and due <= now:
                attempt = int(job.get('retry_count') or 1)
                job.update(done=0, total=0, speed_bps=0, unit='preparing', next_retry_at=0)
                self._event(job, 'pending', f'Auto-retrying (#{attempt}/{len(self._retry_delays)})')
                changed = True
        if changed:
            try:
                self._save()
            except (OSError, ValueError):
                self._mark_halted()

    def _next_ready_locked(self):
        now = time.time()
        return next((j for j in self._jobs
                     if j['status'] == 'pending' and (j.get('start_at') or 0) <= now), None)

    def _next_retry_timeout_locked(self):
        due_times = [
            float(j['next_retry_at'])
            for j in self._jobs
            if j['status'] == 'failed' and j.get('next_retry_at', 0) > 0
        ] + [
            float(j['start_at'])
            for j in self._jobs
            if j['status'] == 'pending' and (j.get('start_at') or 0) > 0
        ]
        if not due_times:
            return None
        return max(0.05, min(due_times) - time.time())

    def _disk_space_ok_locked(self):
        """True when the next download may start; holds (without failing jobs) while free space
        is under the floor and releases on its own once space returns. Unknown free space never
        blocks."""
        if self._disk_floor <= 0:
            self._disk_wait = None
            return True
        try:
            free = int(self._free_space())
        except (OSError, ValueError, TypeError):
            free = None
        if free is None or free >= self._disk_floor:
            self._disk_wait = None
            return True
        entering = self._disk_wait is None
        self._disk_wait = {'free_bytes': free, 'floor_bytes': self._disk_floor}
        if entering and self._on_disk_wait is not None:
            try:
                self._on_disk_wait(free, self._disk_floor)
            except Exception:  # an alert must never stop the queue
                pass
        return False

    def _work(self):
        while True:
            with self._condition:
                while not self._closed:
                    disk_held = False
                    if not self._halted:
                        self._promote_due_retries_locked()
                        if not self._halted and self._next_ready_locked() is not None:
                            if self._disk_space_ok_locked():
                                break
                            disk_held = True
                    if not disk_held:
                        # Nothing is waiting to start (cancelled, removed, halted): drop a
                        # stale hold so the UI banner does not outlive it.
                        self._disk_wait = None
                    timeout = None if self._halted else self._next_retry_timeout_locked()
                    if disk_held:
                        timeout = DISK_RECHECK_SECONDS if timeout is None else min(timeout, DISK_RECHECK_SECONDS)
                    self._condition.wait(timeout=timeout)
                if self._closed:
                    return
                job = self._next_ready_locked()
                job['start_at'] = 0
                self._cancel = threading.Event()
                self._active = job['id']
                job['next_retry_at'] = 0
                self._event(job, 'running')
                try:
                    self._save()
                except (OSError, ValueError):
                    self._mark_halted()
                    self._event(job, 'failed', 'State storage failed; queue halted')
                    continue
            storage_failed = False
            self._subtitle_error = ''  # set by this run only, through _progress
            try:
                completed = self._runner(copy.deepcopy(job), self.root, self._cancel,
                    lambda *args: self._progress(job, *args))
                status = 'completed' if completed else 'failed'
                detail = status
            except StorageWriteError as exc:
                log_failure(_log, f"Download {job.get('id', '?')}: storage", exc)
                status, detail = 'failed', STORAGE_STOP
                storage_failed = True
            except Exception as exc:
                # Do not expose provider URLs, query credentials or arbitrary response bodies;
                # the full (secret-masked) reason goes to the server log under this ref.
                ref = log_failure(_log, f"Download {job.get('id', '?')} failed", exc, traceback=False)
                status, detail = 'failed', f'{download_reason(exc)} (ref {ref})'
            gave_up = None
            with self._condition:
                self._active = None
                if not storage_failed and self._cancel.is_set():
                    status = detail = 'cancelled'
                final_status = 'interrupted' if self._closed and not storage_failed else status
                self._event(job, final_status, detail)
                if final_status == 'failed' and not storage_failed and self._retry_delays:
                    attempt = int(job.get('retry_count') or 0) + 1
                    if attempt <= len(self._retry_delays):
                        delay = float(self._retry_delays[attempt - 1])
                        job['retry_count'] = attempt
                        job['max_retries'] = len(self._retry_delays)
                        job['next_retry_at'] = time.time() + delay
                        job['logs'] = (
                            job['logs']
                            + [f'Auto-retry #{attempt}/{len(self._retry_delays)} scheduled in {_fmt_retry_delay(delay)}']
                        )[-30:]
                    else:
                        job['next_retry_at'] = 0
                        job['logs'] = (job['logs'] + ['Auto-retry limit reached; click Retry manually'])[-30:]
                        gave_up = (copy.deepcopy(job), detail)
                elif final_status == 'failed' and not storage_failed:  # auto-retry is off
                    gave_up = (copy.deepcopy(job), detail)
                elif final_status in {'completed', 'cancelled'}:
                    job['next_retry_at'] = 0
                    if final_status == 'completed':
                        job['retry_count'] = 0
                if storage_failed:
                    self._mark_halted()
                try:
                    self._save()
                except (OSError, ValueError):
                    self._mark_halted()
                hist = getattr(self, '_history', None)
                if hist is not None and final_status in {'completed', 'failed', 'cancelled'}:
                    actress_txt = ', '.join(job.get('actresses') or [])
                    extra = f"{job.get('resolution', 'highest')}" + (f" · {actress_txt}" if actress_txt else '')
                    url = job.get('url', '')
                    name, size = url, 0
                    if final_status == 'completed':
                        name, size = self._saved_file(job)
                        # The name is now the file, so keep the source findable.
                        detail = f'{extra} · {url}' if name != url else extra
                    hist.record('download', final_status, name, detail=detail, size=size)
                cb = self._on_job_complete
                job_snap = copy.deepcopy(job) if (cb is not None and final_status == 'completed') else None
                subtitle_error = self._subtitle_error if final_status == 'completed' else ''
                if subtitle_error:
                    if hist is not None:
                        hist.record('subtitle', 'failed', job.get('output_path') or job.get('url', ''),
                                    detail=subtitle_error)
                    if job_snap is not None:
                        job_snap['subtitle_error'] = subtitle_error
                        # Keep the local video, or the subtitles could never be made from it.
                        job_snap['delete_after_export'] = False
            if gave_up is not None and self._on_give_up is not None:
                try:
                    self._on_give_up(*gave_up)
                except Exception:  # an alert must never stop the queue
                    pass
            if job_snap is not None and cb is not None:
                try:
                    cb(job_snap)
                except Exception:
                    pass

    def close(self):
        with self._condition:
            self._closed = True
            self._cancel.set()
            self._condition.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=10)
