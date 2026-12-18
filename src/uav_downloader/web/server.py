"""Small same-origin authenticated HTTP surface, deliberately not a file server."""
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import secrets
import threading
import time
from urllib.parse import quote, urlsplit

from uav_downloader.core.storage import StorageWriteError
from uav_downloader.subtitles import engine as subtitle_engine
from .library import (
    GroqSettingsStore,
    LibrarySubtitleRunner,
    TranslationLlmStore,
    MAX_SUBTITLE_BYTES,
    COVER_EXTENSIONS,
    VIDEO_EXTENSIONS,
    resolve_safe_path,
    sanitize_segment,
    scan_library,
    srt_to_vtt,
)
from . import auth as auth_mod
from . import converter as converter_mod
from . import enhance as enhance_mod
from . import filemanager as filemanager_mod
from . import history as history_mod
from . import metrics as metrics_mod
from . import notify as notify_mod
from . import pikpak as pikpak_mod
from . import task_store as task_store_mod
from . import queue as queue_mod
from . import watch as watch_mod
from . import healthcheck as health_mod
from . import rapidgator as rapidgator_mod
from . import disk_forecast as disk_forecast_mod
from . import state_backup as state_backup_mod
from . import retention as retention_mod
from . import glossary_store as glossary_mod
from . import library_tags as library_tags_mod
from . import subsearch as subsearch_mod
from . import tasks as tasks_mod
from . import routes_admin
from . import routes_files
from . import routes_library
from .ui import HTML, CSS, JS, FAVICON_SVG

MAX_BODY = 256 * 1024
MAX_SUBTITLE_BODY = MAX_SUBTITLE_BYTES + 4096
MAX_TEXT_BODY = filemanager_mod.MAX_TEXT_BYTES + 4096
MAX_UPLOAD_BYTES = 4 * 1024 * 1024 * 1024  # 4 GiB


def validate_token(value):
    # A length check cannot prove randomness; documentation mandates secrets.token_urlsafe.
    if (not isinstance(value, str) or not 32 <= len(value) <= 256
            or len(set(value)) < 12 or not re.fullmatch(r'[A-Za-z0-9_-]+', value)):
        raise ValueError('UAV_WEB_TOKEN must be a random URL-safe token of at least 32 characters')
    return value


class BoundedServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 16

    def __init__(self, *args, **kwargs):
        self.slots = threading.BoundedSemaphore(24)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def make_server(host, port, token, queue, allowed_hosts=None, *, username=None, password=None):
    valid_token = validate_token(token) if token is not None else None
    valid_password = auth_mod.validate_password(password) if password is not None else None
    if valid_token is None and valid_password is None:
        raise ValueError('Either UAV_WEB_PASSWORD (Basic Auth) or UAV_WEB_TOKEN must be configured')
    state_dir = getattr(queue, 'state_dir', queue.root)
    started_at = time.monotonic()
    auth_store = auth_mod.AuthStore(
        state_dir,
        default_username=username or os.environ.get('UAV_WEB_USER') or 'admin',
        default_password=valid_password or os.environ.get('UAV_WEB_PASSWORD') or None,
        legacy_token=valid_token,
    )
    admin_runtime = auth_mod.AdminRuntimeSettings(state_dir)
    notifier = notify_mod.WebhookNotifier(state_dir)
    history_log = history_mod.HistoryLog(state_dir)
    task_store = task_store_mod.TaskStore(state_dir)
    groq_store = GroqSettingsStore(state_dir)
    translator_store = TranslationLlmStore(state_dir)
    queue_mod.SUBTITLE_SCOPE = lambda: subtitle_engine._translation_profile_scope(
        translator_store.build_profile(None))
    glossary_store = glossary_mod.GlossaryStore(state_dir)
    lib_tags = library_tags_mod.LibraryTags(state_dir)
    sub_search = subsearch_mod.SubtitleSearch(queue.root)
    from uav_downloader.subtitles import glossary as subtitle_glossary
    subtitle_glossary.set_provider(glossary_store.entries)
    queue._history = history_log
    subtitle_runner = LibrarySubtitleRunner(
        queue.root,
        notifier=notifier,
        history=history_log,
        task_store=task_store,
        translator_store=translator_store,
    )
    heavy_lock = threading.Lock()
    enhance_runner = enhance_mod.EnhanceRunner(
        queue.root, notifier=notifier, history=history_log, heavy_lock=heavy_lock,
    )
    export_runner = converter_mod.CloudExportRunner(queue.root, notifier=notifier, history=history_log)
    convert_runner = converter_mod.ConvertRunner(
        queue.root,
        enhance_runner=enhance_runner,
        subtitle_runner=subtitle_runner,
        export_runner=export_runner,
        notifier=notifier,
        history=history_log,
        heavy_lock=heavy_lock,
    )
    rg_store = rapidgator_mod.configure(state_dir)
    state_bk = state_backup_mod.StateBackup(
        state_dir, notifier=notifier, history=history_log,
        autostart=os.environ.get('UAV_STATE_BACKUP', '1') != '0',
    )
    retention = retention_mod.Retention(
        state_dir, queue.root, notifier=notifier, history=history_log,
        is_busy=lambda: bool((lambda b: b['total_running'] + b['total_queued'])(task_board.snapshot())),
        autostart=os.environ.get('UAV_RETENTION', '1') != '0',
    )
    health = health_mod.SubtitleHealthCheck(
        state_dir, notifier=notifier, history=history_log,
        is_busy=lambda: subtitle_runner.snapshot().get('status') == 'running' or heavy_lock.locked(),
        translator_profile=translator_store.build_profile,
        extra_checks=[('State backup', state_bk.health)],
        autostart=os.environ.get('UAV_HEALTHCHECK', '1') != '0',
    )
    disk_fc = disk_forecast_mod.DiskForecast(
        state_dir, queue.root, notifier=notifier, history=history_log,
        threshold_alert=lambda: metrics_mod.check_disk_alert(metrics_mod.system_metrics(queue.root), notifier),
        autostart=os.environ.get('UAV_DISK_FORECAST', '1') != '0',
    )
    watch_mgr = watch_mod.WatchManager(state_dir, queue, history=history_log, notifier=notifier)
    pikpak_runner = pikpak_mod.PikPakPullRunner(
        queue.root,
        subtitle_runner,
        convert_runner=convert_runner,
        enhance_runner=enhance_runner,
        export_runner=export_runner,
        notifier=notifier,
        history=history_log,
    )
    task_board = tasks_mod.TaskBoard({
        'subtitle': subtitle_runner, 'convert': convert_runner, 'enhance': enhance_runner,
        'export': export_runner, 'pikpak': pikpak_runner,
    }, state_dir=state_dir)
    def _on_download_complete(job):
        rel_path = str(job.get('output_path') or '').strip()
        if not rel_path:
            return
        auto_enh = str(job.get('auto_enhance') or 'none').strip()
        auto_mux = str(job.get('auto_mux') or 'none').strip()
        auto_exp = str(job.get('auto_export') or 'none').strip()
        del_after = bool(job.get('delete_after_export', False))
        try:
            if auto_enh != 'none':
                cb = None
                if auto_exp != 'none':
                    def _exp_cb(out_rel: str, d=auto_exp, da=del_after):
                        export_runner.enqueue(out_rel, d, include_subtitles=True, delete_after_export=da)
                    cb = _exp_cb
                enhance_runner.enqueue(rel_path, auto_enh, preview=False, on_complete=cb)
            elif auto_mux != 'none':
                mux_preset = 'mux_softsub' if auto_mux == 'softsub' else 'burn_hardsub'
                convert_runner.enqueue(
                    rel_path, mux_preset,
                    export_dest=auto_exp,
                    delete_after_export=del_after,
                )
            elif auto_exp != 'none':
                export_runner.enqueue(
                    rel_path, auto_exp,
                    include_subtitles=True,
                    delete_after_export=del_after,
                )
        except Exception:
            pass

    if getattr(queue, '_on_job_complete', None) is None:
        queue._on_job_complete = _on_download_complete

    # Auto-resume any persisted subtitle jobs interrupted by a server restart
    for saved_sub in task_store.pop_all('subtitle'):
        try:
            subtitle_runner.start(
                str(saved_sub.get('path') or ''),
                str(saved_sub.get('mode') or 'th'),
                asr_engine=str(saved_sub.get('asr_engine') or 'auto'),
                translator=str(saved_sub.get('translator') or 'auto'),
            )
        except Exception:
            pass
    stream_lock = threading.Lock()
    stream_tickets: dict[str, tuple] = {}
    frame_tickets: dict[str, tuple[bytes, float]] = {}

    def _issue_frame_ticket(jpeg_bytes: bytes) -> str:
        now = time.monotonic()
        tok = secrets.token_urlsafe(24)
        with stream_lock:
            expired = [k for k, v in frame_tickets.items() if v[1] < now]
            for k in expired:
                frame_tickets.pop(k, None)
            if len(frame_tickets) > 48:
                for k in list(frame_tickets)[:16]:
                    frame_tickets.pop(k, None)
            frame_tickets[tok] = (jpeg_bytes, now + 300)
        return tok

    def _issue_ticket(path, mime: str, is_vtt: bool = False) -> str:
        now = time.monotonic()
        tok = secrets.token_urlsafe(24)
        with stream_lock:
            expired = [k for k, v in stream_tickets.items() if v[3] < now]
            for k in expired:
                stream_tickets.pop(k, None)
            if len(stream_tickets) > 256:
                for k in list(stream_tickets)[:64]:
                    stream_tickets.pop(k, None)
            stream_tickets[tok] = (path, mime, is_vtt, now + 6 * 3600)
        return tok

    cover_keys: dict[str, float] = {}
    cover_paths: dict[str, str] = {}
    cover_secret = secrets.token_bytes(32)

    def _cover_key() -> str:
        now = time.monotonic()
        with stream_lock:
            for k in [k for k, exp in cover_keys.items() if exp < now]:
                cover_keys.pop(k, None)
            live = [k for k, exp in cover_keys.items() if exp - now > 3600]
            if live:
                return live[0]
            key = secrets.token_urlsafe(24)
            cover_keys[key] = now + 12 * 3600
            return key

    def _attach_covers(payload: dict) -> None:
        key = _cover_key()
        fresh: dict[str, str] = {}
        for v in payload.get('videos') or []:
            rel = v.pop('cover', '')
            if not rel:
                v['cover_url'] = ''
                continue
            cid = hmac.new(cover_secret, rel.encode('utf-8'), hashlib.sha256).hexdigest()[:24]
            fresh[cid] = rel
            v['cover_url'] = f'/api/cover/{key}/{cid}'
        with stream_lock:
            cover_paths.clear()
            cover_paths.update(fresh)

    def _library_payload():
        from uav_downloader.subtitles import engine as subtitle_engine
        enh_caps = enhance_mod.capabilities()
        cld_caps = converter_mod.cloud_capabilities()
        exp_snap = export_runner.snapshot()
        enh_snap = enhance_runner.snapshot()
        conv_snap = convert_runner.snapshot()
        sub_snap = subtitle_runner.snapshot()
        payload = scan_library(queue.root, sub_snap)
        _attach_covers(payload)
        lib_tags.attach(payload)
        payload['enhance_task'] = enh_snap
        payload['enhance_capabilities'] = enh_caps
        payload['convert_task'] = conv_snap
        payload['export_task'] = exp_snap
        payload['cloud_capabilities'] = cld_caps
        payload['subtitle_capabilities'] = {
            'whisper_engine': subtitle_engine.active_whisper_engine(),
            **groq_store.status(),
            **translator_store.status(),
        }
        return payload

    route_ctx = routes_files.RouteContext(root=queue.root, pikpak_runner=pikpak_runner, lib_tags=lib_tags)
    library_ctx = routes_library.LibraryContext(
        root=queue.root, subtitle_runner=subtitle_runner, groq_store=groq_store,
        translator_store=translator_store, enhance_runner=enhance_runner,
        convert_runner=convert_runner, export_runner=export_runner, pikpak_runner=pikpak_runner,
        sub_search=sub_search, lib_tags=lib_tags, issue_frame_ticket=_issue_frame_ticket,
        issue_ticket=_issue_ticket, library_payload=_library_payload,
    )
    admin_ctx = routes_admin.AdminContext(
        task_board=task_board, watch_mgr=watch_mgr, retention=retention, state_bk=state_bk,
        health=health, rg_store=rg_store, glossary_store=glossary_store,
    )

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.0'

        def setup(self):
            super().setup()
            self.connection.settimeout(8)

        def log_message(self, *_args):
            pass  # Never log Authorization, attacker-controlled paths or token query strings.

        def _send(self, status, payload, kind='application/json; charset=utf-8', extra_headers=None):
            if isinstance(payload, (dict, list)):
                payload = json.dumps(payload, ensure_ascii=True).encode()
            elif isinstance(payload, str):
                payload = payload.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(payload)))
            extra_headers = dict(extra_headers or {})
            self.send_header('Cache-Control', extra_headers.pop('Cache-Control', 'no-store'))
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Content-Security-Policy',
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; img-src 'self'; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'none'; object-src 'none'")
            if extra_headers:
                for hk, hv in extra_headers.items():
                    self.send_header(hk, hv)
            self.end_headers()
            self.wfile.write(payload)

        def _guard(self):
            hosts = self.headers.get_all('Host', [])
            if len(hosts) != 1 or hosts[0].lower() not in self.server.allowed_hosts:
                self._send(403, {'error': 'Host is not allowed'})
                return False
            if '?' in self.path or '#' in self.path:
                self._send(400, {'error': 'Query parameters are not accepted'})
                return False
            origin = self.headers.get('Origin')
            if origin:
                try:
                    parsed = urlsplit(origin)
                    valid = (parsed.scheme in {'http', 'https'} and parsed.netloc.lower() == hosts[0].lower()
                             and not parsed.path and not parsed.query and not parsed.fragment)
                except ValueError:
                    valid = False
                if not valid:
                    self._send(403, {'error': 'Cross-origin request denied'})
                    return False
            return True

        def _client_ip(self):
            peer = self.client_address[0] if self.client_address else ''
            # Trust proxy headers only from a loopback peer (nginx on the same host).
            if peer in ('127.0.0.1', '::1'):
                fwd = (self.headers.get('X-Real-IP') or '').strip()
                if not fwd:
                    fwd = (self.headers.get('X-Forwarded-For') or '').split(',')[-1].strip()
                if fwd and len(fwd) <= 64:
                    return fwd
            return peer

        def _auth(self):
            values = self.headers.get_all('Authorization', [])
            value = values[0] if len(values) == 1 else ''
            ok, authed_user = auth_store.verify_header(value, self._client_ip())
            if not ok:
                hdrs = None
                if self.headers.get('X-Requested-With') != 'fetch':
                    hdrs = {'WWW-Authenticate': 'Basic realm="UAV Admin", charset="UTF-8"'}
                self._send(401, {'error': 'Authentication required'}, extra_headers=hdrs)
                return False
            self._authed_user = authed_user
            return True

        def _send_file(self, path):
            size = path.stat().st_size
            ext = path.suffix.lower()
            if ext == '.srt':
                kind = 'text/plain; charset=utf-8'
            elif ext == '.mp4':
                kind = 'video/mp4'
            else:
                kind = 'application/octet-stream'
            encoded_name = quote(path.name, safe='')
            self.connection.settimeout(60)
            self.send_response(200)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(size))
            self.send_header('Content-Disposition', f"attachment; filename*=UTF-8''{encoded_name}")
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Frame-Options', 'DENY')
            self.end_headers()
            with open(path, 'rb') as handle:
                while True:
                    chunk = handle.read(256 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

        def do_GET(self):
            if not self._guard():
                return
            static = {'/': (HTML, 'text/html; charset=utf-8'),
                      '/app.css': (CSS, 'text/css; charset=utf-8'),
                      '/app.js': (JS, 'text/javascript; charset=utf-8'),
                      '/favicon.svg': (FAVICON_SVG, 'image/svg+xml; charset=utf-8'),
                      '/favicon.ico': (FAVICON_SVG, 'image/svg+xml; charset=utf-8')}
            if self.path in static:
                self._send(200, *static[self.path])
            elif self.path == '/api/queue':
                if self._auth():
                    self._send(200, queue.snapshot())
            elif self.path == '/api/library':
                if self._auth():
                    self._send(200, _library_payload())
            elif self.path == '/api/rapidgator':
                if self._auth():
                    self._send(200, rg_store.status())
            elif self.path == '/api/tasks':
                if self._auth():
                    self._send(200, task_board.snapshot())
            elif self.path == '/api/subtitle/glossary':
                if self._auth():
                    self._send(200, glossary_store.status())
            elif self.path == '/api/retention':
                if self._auth():
                    self._send(200, retention.status())
            elif self.path == '/api/backup/state':
                if self._auth():
                    self._send(200, state_bk.status())
            elif self.path == '/api/health/subtitles':
                if self._auth():
                    self._send(200, health.status())
            elif self.path == '/api/watch':
                if self._auth():
                    self._send(200, watch_mgr.list())
            elif self.path == '/api/pikpak/status':
                if self._auth():
                    self._send(200, {
                        'available': pikpak_mod.available(),
                        'task': pikpak_runner.snapshot(),
                        'convert_task': convert_runner.snapshot(),
                        'export_task': export_runner.snapshot(),
                        'cloud': converter_mod.cloud_capabilities(),
                    })
            elif self.path == '/api/system':
                if self._auth():
                    sys_data = metrics_mod.system_metrics(queue.root)
                    active = []
                    sub = subtitle_runner.snapshot()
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
                        ('pikpak', pikpak_runner.snapshot(), 'PikPak Pull'),
                        ('convert', convert_runner.snapshot(), 'Convert'),
                        ('enhance', enhance_runner.snapshot(), 'AI Enhance'),
                        ('export', export_runner.snapshot(), 'Cloud Export'),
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
                    sys_data['active_tasks'] = active
                    fc = disk_fc.estimate(free=sys_data.get('disk_free') or None)
                    sys_data['disk_growth_per_day'] = fc['growth_bytes_per_day']
                    sys_data['disk_full_in_hours'] = fc['full_in_hours']
                    metrics_mod.check_disk_alert(sys_data, notifier)
                    self._send(200, sys_data)
            elif self.path == '/api/notify/config':
                if self._auth():
                    self._send(200, notifier.get_public_config())
            elif self.path == '/api/admin/info':
                if self._auth():
                    self._send(200, {
                        **auth_store.status(),
                        'uptime_seconds': int(time.monotonic() - started_at),
                        'settings': admin_runtime.snapshot(),
                    })
            elif self.path == '/api/history':
                if self._auth():
                    self._send(200, {
                        'entries': history_log.list(limit=300),
                        'total': history_log.count(),
                    })
            elif self.path.startswith('/api/cover/'):
                parts = self.path[len('/api/cover/'):].split('/')
                with stream_lock:
                    valid = (len(parts) == 2 and cover_keys.get(parts[0], 0) > time.monotonic())
                    rel = cover_paths.get(parts[1]) if valid else None
                try:
                    target = resolve_safe_path(queue.root, rel, must_exist=True) if rel else None
                except (ValueError, OSError):
                    target = None
                if (target is None or not target.is_file()
                        or target.suffix.lower() not in COVER_EXTENSIONS or target.stat().st_size > 8 * 1024 * 1024):
                    self._send(404, {'error': 'Cover not found'})
                    return
                ctype = {'.png': 'image/png', '.webp': 'image/webp'}.get(target.suffix.lower(), 'image/jpeg')
                self._send(200, target.read_bytes(), ctype, {'Cache-Control': 'private, max-age=3600'})
            elif self.path.startswith('/api/frame/'):
                ticket = self.path[len('/api/frame/'):]
                with stream_lock:
                    fentry = frame_tickets.get(ticket)
                if not fentry or fentry[1] < time.monotonic():
                    self._send(404, {'error': 'Frame expired or not found'})
                    return
                self._send(200, fentry[0], 'image/jpeg')
            elif self.path.startswith('/api/stream/'):
                ticket = self.path[len('/api/stream/'):]
                with stream_lock:
                    entry = stream_tickets.get(ticket)
                if not entry or entry[3] < time.monotonic():
                    self._send(404, {'error': 'Stream expired or not found'})
                    return
                target_path, mime, is_vtt, _exp = entry
                if not target_path.is_file():
                    self._send(404, {'error': 'File not found'})
                    return
                if is_vtt:
                    raw_srt = target_path.read_text(encoding='utf-8', errors='replace')
                    vtt_bytes = srt_to_vtt(raw_srt).encode('utf-8')
                    self._send(200, vtt_bytes, 'text/vtt; charset=utf-8')
                    return
                size = target_path.stat().st_size
                range_hdr = self.headers.get('Range', '').strip()
                start, end = 0, size - 1
                status_code = 200
                if range_hdr.startswith('bytes='):
                    m = re.match(r'^bytes=(\d*)-(\d*)$', range_hdr)
                    if m and (m.group(1) or m.group(2)):
                        s_str, e_str = m.groups()
                        if s_str:
                            start = int(s_str)
                            end = int(e_str) if e_str else size - 1
                        else:
                            suffix = int(e_str)
                            start = max(0, size - suffix)
                            end = size - 1
                        if start >= size or start > end:
                            self.send_response(416)
                            self.send_header('Content-Range', f'bytes */{size}')
                            self.end_headers()
                            return
                        end = min(end, size - 1)
                        status_code = 206
                length = max(0, end - start + 1)
                self.send_response(status_code)
                self.send_header('Content-Type', mime)
                self.send_header('Accept-Ranges', 'bytes')
                self.send_header('Content-Length', str(length))
                if status_code == 206:
                    self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                with open(target_path, 'rb') as fh:
                    fh.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = fh.read(min(256 * 1024, remaining))
                        if not chunk:
                            break
                        try:
                            self.wfile.write(chunk)
                        except (BrokenPipeError, ConnectionResetError):
                            break
                        remaining -= len(chunk)
            else:
                self._send(404, {'error': 'Not found'})

        def _handle_upload(self):
            import os
            import tempfile
            from pathlib import Path
            from urllib.parse import unquote

            lengths = self.headers.get_all('Content-Length', [])
            if self.headers.get('Transfer-Encoding') or len(lengths) != 1:
                raise ValueError('Content-Length is required')
            size = int(lengths[0])
            if not 0 < size <= MAX_UPLOAD_BYTES:
                self._send(413, {'error': 'File is empty or exceeds 4 GiB limit'})
                return

            raw_name = unquote(self.headers.get('X-Filename', '')).strip()
            if not raw_name:
                raise ValueError('X-Filename header is required')
            safe_name = sanitize_segment(os.path.basename(raw_name))
            ext = Path(safe_name).suffix.lower()
            if ext not in VIDEO_EXTENSIONS:
                raise ValueError('Unsupported video format')

            raw_folder = unquote(self.headers.get('X-Folder', '')).strip()
            root_resolved = Path(queue.root).resolve()
            dest_dir = root_resolved / sanitize_segment(raw_folder) if raw_folder else root_resolved
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest_path = dest_dir / safe_name
            if dest_path.exists():
                stem = dest_path.stem
                dest_path = dest_dir / f'{stem}_{int(os.getpid())}_{int(len(list(dest_dir.iterdir())))}{ext}'

            self.connection.settimeout(300)
            fd, tmp_name = tempfile.mkstemp(prefix='.upload.', suffix='.tmp', dir=str(dest_dir))
            remaining = size
            try:
                with os.fdopen(fd, 'wb') as handle:
                    while remaining > 0:
                        chunk = self.rfile.read(min(256 * 1024, remaining))
                        if not chunk:
                            raise ValueError('Incomplete upload stream')
                        handle.write(chunk)
                        remaining -= len(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_name, dest_path)
            except BaseException:
                if os.path.exists(tmp_name):
                    try:
                        os.remove(tmp_name)
                    except OSError:
                        pass
                raise

            rel_path = dest_path.relative_to(root_resolved).as_posix()
            history_log.record('upload', 'completed', rel_path, detail='Uploaded via browser', size=size)
            sub_mode = (self.headers.get('X-Subtitle-Mode', 'none') or 'none').strip().lower()
            if sub_mode != 'none':
                subtitle_runner.start(rel_path, sub_mode)
            self._send(201, {
                'uploaded': rel_path,
                'library': _library_payload(),
            })

        def _handle_file_upload(self):
            import os
            import tempfile
            from pathlib import Path
            from urllib.parse import unquote

            lengths = self.headers.get_all('Content-Length', [])
            if self.headers.get('Transfer-Encoding') or len(lengths) != 1:
                raise ValueError('Content-Length is required')
            size = int(lengths[0])
            if not 0 < size <= MAX_UPLOAD_BYTES:
                self._send(413, {'error': 'File is empty or exceeds 4 GiB limit'})
                return

            raw_name = unquote(self.headers.get('X-Filename', '')).strip()
            if not raw_name:
                raise ValueError('X-Filename header is required')
            safe_name = sanitize_segment(os.path.basename(raw_name))
            if safe_name in {'', '.', '..'}:
                raise ValueError('Invalid filename')

            raw_dir = unquote(self.headers.get('X-Dir', '')).strip()
            root_resolved = Path(queue.root).resolve()
            dest_dir = filemanager_mod.resolve_entry(root_resolved, raw_dir, must_exist=True, allow_root=True)
            if not dest_dir.is_dir():
                raise ValueError('Target directory does not exist')
            dest_path = (dest_dir / safe_name).resolve()
            if not dest_path.is_relative_to(root_resolved):
                raise ValueError('Destination escapes download root')
            if dest_path.exists():
                stem = dest_path.stem
                suffix = dest_path.suffix
                dest_path = dest_dir / f'{stem}_{int(time.time())}{suffix}'

            self.connection.settimeout(300)
            fd, tmp_name = tempfile.mkstemp(prefix='.fmupload.', suffix='.tmp', dir=str(dest_dir))
            remaining = size
            try:
                with os.fdopen(fd, 'wb') as handle:
                    while remaining > 0:
                        chunk = self.rfile.read(min(256 * 1024, remaining))
                        if not chunk:
                            raise ValueError('Incomplete upload stream')
                        handle.write(chunk)
                        remaining -= len(chunk)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_name, dest_path)
            except BaseException:
                if os.path.exists(tmp_name):
                    try:
                        os.remove(tmp_name)
                    except OSError:
                        pass
                raise

            rel_path = dest_path.relative_to(root_resolved).as_posix()
            history_log.record('upload', 'completed', rel_path, detail='Uploaded via File Manager', size=size)
            self._send(201, {
                'uploaded': rel_path,
                'listing': filemanager_mod.list_dir(queue.root, raw_dir),
            })

        def do_POST(self):
            if not self._guard() or not self._auth():
                return
            try:
                if self.path == '/api/library/upload':
                    self._handle_upload()
                    return
                if self.path == '/api/files/upload':
                    self._handle_file_upload()
                    return
                lengths = self.headers.get_all('Content-Length', [])
                if self.headers.get('Transfer-Encoding') or len(lengths) != 1:
                    raise ValueError('Content-Length is required; chunked bodies are not accepted')
                size = int(lengths[0])
                max_size = (
                    MAX_SUBTITLE_BODY if self.path == '/api/library/subtitle/save'
                    else (MAX_TEXT_BODY if self.path == '/api/files/save' else MAX_BODY)
                )
                if not 0 < size <= max_size:
                    self._send(413, {'error': 'Request is too large or empty'})
                    return
                if self.headers.get_content_type() != 'application/json':
                    raise ValueError('Use application/json')
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ValueError('Incomplete request body')
                data = json.loads(raw.decode('utf-8'))
                if not isinstance(data, dict):
                    raise ValueError('Expected an object')
                split_route = routes_files.POST_ROUTES.get(self.path)
                if split_route is not None:
                    split_route(self, data, route_ctx)
                    return
                library_route = routes_library.POST_ROUTES.get(self.path)
                if library_route is not None:
                    library_route(self, data, library_ctx)
                    return
                admin_route = routes_admin.POST_ROUTES.get(self.path)
                if admin_route is not None:
                    admin_route(self, data, admin_ctx)
                    return
                if self.path == '/api/queue':
                    if set(data) != {'jobs'}:
                        raise ValueError('Expected only jobs')
                    added, duplicates = queue.add_checked(data['jobs'])
                    self._send(201 if added else 200, {'jobs': added, 'duplicates': duplicates})
                    return
                if self.path in {'/api/resume', '/api/clear', '/api/clear-failed'}:
                    if data:
                        raise ValueError('Expected an empty object')
                    if self.path == '/api/resume':
                        queue.resume()
                    elif self.path == '/api/clear':
                        queue.clear()
                    else:
                        queue.clear_failed()
                elif self.path in {'/api/cancel', '/api/retry', '/api/remove', '/api/start-now'}:
                    if set(data) != {'id'} or not isinstance(data['id'], str):
                        raise ValueError('Expected only id')
                    if self.path == '/api/cancel':
                        queue.cancel(data['id'])
                    elif self.path == '/api/retry':
                        queue.retry(data['id'])
                    elif self.path == '/api/start-now':
                        queue.start_now(data['id'])
                    else:
                        queue.remove(data['id'])
                elif self.path == '/api/notify/config':
                    cfg = notifier.update(data)
                    self._send(200, cfg)
                    return
                elif self.path == '/api/admin/credentials':
                    allowed_cred = {'current_password', 'new_username', 'new_password'}
                    if not set(data) <= allowed_cred or 'current_password' not in data:
                        raise ValueError('Expected current_password and new_username/new_password')
                    res = auth_store.update_credentials(
                        current_password=data.get('current_password', ''),
                        new_username=data.get('new_username'),
                        new_password=data.get('new_password'),
                    )
                    history_log.record('admin', 'completed', res['username'], detail='Updated admin Basic Auth credentials')
                    self._send(200, res)
                    return
                elif self.path == '/api/admin/runtime':
                    updated = admin_runtime.update(data)
                    history_log.record('admin', 'completed', 'runtime settings', detail='Updated admin runtime settings')
                    self._send(200, {'settings': updated})
                    return
                elif self.path == '/api/notify/test':
                    if data:
                        raise ValueError('Expected an empty object')
                    sent = notifier.send_test()
                    self._send(200, {'sent': sent})
                    return
                elif self.path == '/api/history/clear':
                    if data:
                        raise ValueError('Expected an empty object')
                    removed = history_log.clear()
                    self._send(200, {'cleared': removed, 'entries': [], 'total': 0})
                    return
                elif self.path == '/api/system/cleanup':
                    if not set(data) <= {'dry_run'}:
                        raise ValueError('Expected optional dry_run')
                    dry_run = bool(data.get('dry_run', False))
                    if not dry_run:
                        q_snap = queue.snapshot()
                        has_active_dl = any(
                            j.get('status') in {'pending', 'running', 'cancelling'}
                            for j in (q_snap.get('jobs') or [])
                        )
                        has_active_runner = any(
                            r.snapshot().get('status') == 'running'
                            for r in (subtitle_runner, enhance_runner, convert_runner, export_runner, pikpak_runner)
                        )
                        if has_active_dl or has_active_runner:
                            raise ValueError('Cannot clean temp files while a job is running')
                    res = metrics_mod.cleanup_temp_artifacts(queue.root, dry_run=dry_run)
                    if not dry_run and res.get('removed_count', 0) > 0:
                        history_log.record(
                            'cleanup', 'completed', f"{res['removed_count']} temp items",
                            detail=f"freed {round(res['freed_bytes'] / (1024 * 1024), 1)} MB",
                            size=int(res['freed_bytes']),
                        )
                    self._send(200, res)
                    return
                else:
                    self._send(404, {'error': 'Not found'})
                    return
                self._send(200, queue.snapshot())
            except FileNotFoundError:
                self._send(404, {'error': 'File not found'})
            except KeyError:
                self._send(404, {'error': 'Job not found'})
            except StorageWriteError:
                self._send(503, {'error': 'Storage failed; queue halted. Check disk health before resuming.'})
            except (ValueError, UnicodeError, TypeError, RecursionError) as exc:
                msg = str(exc).strip()
                if not msg or len(msg) > 200:
                    msg = 'Invalid request or unsupported URL/settings'
                self._send(400, {'error': msg})
            except OSError:
                self._send(503, {'error': 'I/O unavailable'})

    server = BoundedServer((host, port), Handler)
    actual_port = server.server_port
    defaults = {f'localhost:{actual_port}', f'127.0.0.1:{actual_port}'}
    if host not in {'0.0.0.0', '::', ''}:
        defaults.add(f'{host.lower()}:{actual_port}')
    server.allowed_hosts = {value.lower() for value in (allowed_hosts or defaults)}
    return server
