"""Small same-origin authenticated HTTP surface, deliberately not a file server."""
import gzip
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import secrets
import sys
import threading
import time
from urllib.parse import quote, urlsplit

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
from .compress import StaticAsset, accepts_gzip, etag_matches, worth_gzip
from . import converter as converter_mod
from . import enhance as enhance_mod
from . import filemanager as filemanager_mod
from . import history as history_mod
from . import metrics as metrics_mod
from . import notify as notify_mod
from . import pikpak as pikpak_mod
from . import task_store as task_store_mod
from .runner_pause import ExportStep, MuxStep
from . import queue as queue_mod
from . import watch as watch_mod
from . import healthcheck as health_mod
from . import rapidgator as rapidgator_mod
from . import cloud_index as cloud_index_mod
from . import disk_forecast as disk_forecast_mod
from . import errors as errors_mod
from . import restarts as restarts_mod
from . import state_backup as state_backup_mod
from . import retention as retention_mod
from . import glossary_store as glossary_mod
from . import library_tags as library_tags_mod
from . import subsearch as subsearch_mod
from . import tasks as tasks_mod
from . import routes_admin
from . import routes_core
from . import routes_get
from . import routes_files
from . import routes_library
from .ui import HTML, CSS, FONT_FILES, JS_FILES, FAVICON_SVG

MAX_BODY = 256 * 1024
MAX_SUBTITLE_BODY = MAX_SUBTITLE_BYTES + 4096
MAX_TEXT_BODY = filemanager_mod.MAX_TEXT_BYTES + 4096
MAX_UPLOAD_BYTES = 4 * 1024 * 1024 * 1024  # 4 GiB

# Compressed and fingerprinted once, when the server starts.
STATIC_ASSETS = {
    '/': StaticAsset(HTML, 'text/html; charset=utf-8'),
    '/app.css': StaticAsset(CSS, 'text/css; charset=utf-8'),
    '/favicon.svg': StaticAsset(FAVICON_SVG, 'image/svg+xml; charset=utf-8'),
    '/favicon.ico': StaticAsset(FAVICON_SVG, 'image/svg+xml; charset=utf-8'),
    **{path: StaticAsset(text, 'text/javascript; charset=utf-8') for path, text in JS_FILES.items()},
    **{path: StaticAsset(data, 'font/woff2', 'public, max-age=604800')
       for path, data in FONT_FILES.items()},
}


def validate_token(value):
    # A length check cannot prove randomness; documentation mandates secrets.token_urlsafe.
    if (not isinstance(value, str) or not 32 <= len(value) <= 256
            or len(set(value)) < 12 or not re.fullmatch(r'[A-Za-z0-9_-]+', value)):
        raise ValueError('UAV_WEB_TOKEN must be a random URL-safe token of at least 32 characters')
    return value


log = errors_mod.get_logger('web')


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

    def handle_error(self, request, client_address):
        # Replaces socketserver's bare stderr traceback with a redacted log line.
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, TimeoutError)):
            return
        if exc is not None:
            errors_mod.log_failure(log, 'HTTP connection failed', exc)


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
        queue.root, notifier=notifier, history=history_log, heavy_lock=heavy_lock, task_store=task_store,
    )
    export_runner = converter_mod.CloudExportRunner(
        queue.root, notifier=notifier, history=history_log, task_store=task_store)
    convert_runner = converter_mod.ConvertRunner(
        queue.root,
        enhance_runner=enhance_runner,
        subtitle_runner=subtitle_runner,
        export_runner=export_runner,
        notifier=notifier,
        history=history_log,
        heavy_lock=heavy_lock,
        task_store=task_store,
    )
    rg_store = rapidgator_mod.configure(state_dir)
    state_bk = state_backup_mod.StateBackup(
        state_dir, notifier=notifier, history=history_log,
        autostart=os.environ.get('UAV_STATE_BACKUP', '1') != '0',
    )
    retention = retention_mod.Retention(
        state_dir, queue.root, notifier=notifier, history=history_log,
        # A failed upload that waits for its next try needs its local file too.
        is_busy=lambda: bool((lambda b: b['total_running'] + b['total_queued'] + b['total_waiting'])(task_board.snapshot())),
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
        threshold_alert=lambda: metrics_mod.check_disk_alert(metrics_mod.system_metrics(queue.root), notifier, queue.root),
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
        task_store=task_store,
    )
    task_board = tasks_mod.TaskBoard({
        'subtitle': subtitle_runner, 'convert': convert_runner, 'enhance': enhance_runner,
        'export': export_runner, 'pikpak': pikpak_runner,
    }, state_dir=state_dir)
    export_runner.in_use = lambda rel: task_board.uses(rel, ignore='export')
    cloud_index = cloud_index_mod.CloudIndex(
        state_dir, autostart=os.environ.get('UAV_CLOUD_INDEX', '1') != '0')
    export_runner.on_uploaded = pikpak_runner.on_uploaded = cloud_index.add
    queue.find_in_cloud = cloud_index.find
    def _on_download_complete(job):
        rel_path = str(job.get('output_path') or '').strip()
        if job.get('subtitle_error'):
            notifier.notify('failed', f"AI Subtitle ({job.get('subtitle_mode')}) failed",
                            f"{rel_path or job.get('url', '')}: {job['subtitle_error']}")
        if not rel_path:
            return
        auto_enh = str(job.get('auto_enhance') or 'none').strip()
        auto_mux = str(job.get('auto_mux') or 'none').strip()
        auto_exp = str(job.get('auto_export') or 'none').strip()
        del_after = bool(job.get('delete_after_export', False))
        folder = str(job.get('export_folder') or '')
        mux_preset = {'none': '', 'softsub': 'mux_softsub'}.get(auto_mux, 'burn_hardsub')
        # Never mux a leftover .ja.srt in place of the track that failed.
        mux_blocked = bool(mux_preset and job.get('subtitle_error'))
        try:
            if auto_enh != 'none':
                cb = None
                if mux_blocked:
                    pass
                elif mux_preset:  # after the enhance: it must not work on burned-in text
                    cb = MuxStep(convert_runner, mux_preset, auto_exp, del_after, folder)
                elif auto_exp != 'none':
                    cb = ExportStep(export_runner, auto_exp, folder, del_after)
                enhance_runner.enqueue(rel_path, auto_enh, preview=False, on_complete=cb)
            elif mux_preset:
                if mux_blocked:
                    return
                convert_runner.enqueue(
                    rel_path, mux_preset,
                    export_dest=auto_exp,
                    export_folder=folder,
                    delete_after_export=del_after,
                )
            elif auto_exp != 'none':
                export_runner.enqueue(
                    rel_path, auto_exp,
                    remote_folder=folder,
                    include_subtitles=True,
                    delete_after_export=del_after,
                )
        except Exception as exc:  # a broken follow-up must not fail the download itself
            errors_mod.log_failure(log, f'Auto follow-up for {rel_path} failed', exc)
            notifier.notify('failed', 'Downloaded, but the next step did not start',
                            f'{rel_path}: {errors_mod.public_error(exc, type(exc).__name__)}')

    if getattr(queue, '_on_job_complete', None) is None:
        queue._on_job_complete = _on_download_complete
    if hasattr(queue, '_on_disk_wait') and queue._on_disk_wait is None:
        def _on_disk_wait(free, floor):
            notifier.notify(
                'disk_hold', 'Downloads paused: low disk space',
                f'{free / 1024 ** 3:.1f} GB free, below the {floor / 1024 ** 3:.0f} GB floor. '
                'The queue resumes on its own once space is freed.',
            )
        queue._on_disk_wait = _on_disk_wait
    if hasattr(queue, '_on_halt') and queue._on_halt is None:
        def _on_halt():
            notifier.notify(
                'queue_halted', 'Download queue halted: storage failed',
                'Saving queue state failed, so no new downloads will start. '
                'Check the disk, then press Resume in the Queue tab.',
            )
        queue._on_halt = _on_halt
    if hasattr(queue, '_on_give_up') and queue._on_give_up is None:
        def _on_give_up(job, reason):
            tries = int(job.get('retry_count') or 0)
            notifier.notify(
                'failed', 'Download failed' + (f" after {tries} auto-retr{'y' if tries == 1 else 'ies'}" if tries else ''),
                f"{job.get('url', '')}: {reason}",
            )
        queue._on_give_up = _on_give_up
    starts, restart_loop = restarts_mod.record_start(state_dir)
    if restart_loop:
        log.error('Service restarted %d times in %d minutes', starts,
                  restarts_mod.RESTART_WINDOW_SECONDS // 60)
        notifier.notify(
            'restart_loop', 'UAV Downloader keeps restarting',
            f'{starts} starts in the last {restarts_mod.RESTART_WINDOW_SECONDS // 60} minutes. '
            'Check: journalctl -u uav-downloader',
        )

    # Resume the background tasks a restart interrupted.
    subtitle_runner.export_runner = enhance_runner.export_runner = export_runner
    enhance_runner.convert_runner = convert_runner
    resumable = (export_runner, subtitle_runner, convert_runner, enhance_runner, pikpak_runner)
    for runner in resumable:
        runner.restore()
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

    route_ctx = routes_files.RouteContext(root=queue.root, pikpak_runner=pikpak_runner,
                                          subtitle_runner=subtitle_runner, lib_tags=lib_tags,
                                          issue_ticket=_issue_ticket)
    library_ctx = routes_library.LibraryContext(
        root=queue.root, subtitle_runner=subtitle_runner, groq_store=groq_store,
        translator_store=translator_store, enhance_runner=enhance_runner,
        convert_runner=convert_runner, export_runner=export_runner, pikpak_runner=pikpak_runner,
        sub_search=sub_search, lib_tags=lib_tags, issue_frame_ticket=_issue_frame_ticket,
        issue_ticket=_issue_ticket, library_payload=_library_payload,
    )
    core_ctx = routes_core.CoreContext(
        queue=queue, notifier=notifier, auth_store=auth_store, admin_runtime=admin_runtime,
        history_log=history_log,
        runners=(subtitle_runner, enhance_runner, convert_runner, export_runner, pikpak_runner),
        subtitle_runner=subtitle_runner,
    )
    get_ctx = routes_get.GetContext(
        queue=queue, library_payload=_library_payload, rg_store=rg_store, task_board=task_board,
        glossary_store=glossary_store, retention=retention, state_bk=state_bk, health=health,
        watch_mgr=watch_mgr, subtitle_runner=subtitle_runner, pikpak_runner=pikpak_runner,
        convert_runner=convert_runner, enhance_runner=enhance_runner, export_runner=export_runner,
        disk_fc=disk_fc, notifier=notifier, auth_store=auth_store, admin_runtime=admin_runtime,
        history_log=history_log, started_at=started_at,
    )
    admin_ctx = routes_admin.AdminContext(
        task_board=task_board, watch_mgr=watch_mgr, subtitle_runner=subtitle_runner,
        retention=retention, state_bk=state_bk,
        health=health, rg_store=rg_store, glossary_store=glossary_store,
    )

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.0'

        def setup(self):
            super().setup()
            self.connection.settimeout(8)

        def log_message(self, *_args):
            pass  # Never log Authorization, attacker-controlled paths or token query strings.

        def send_response(self, *args, **kwargs):
            self._response_started = True
            super().send_response(*args, **kwargs)

        def _fail(self, exc):
            """Map ``exc`` to a JSON error; log the traceback for unexpected ones."""
            status, message, should_log = errors_mod.map_exception(exc)
            if isinstance(exc, (BrokenPipeError, ConnectionResetError)):
                return  # the client went away; nothing to answer
            if should_log:
                # Only the route prefix: ticket ids in /api/stream/<id> are capabilities,
                # and the raw path is attacker-controlled (control chars, log injection).
                route = '/'.join(str(self.path).split('?', 1)[0].split('/')[:3])
                route = re.sub(r'[^\x21-\x7e]', '?', route)[:80]
                ref = errors_mod.log_failure(log, f'{self.command} {route} failed', exc)
                if status == 500:
                    message = f'{message} (ref {ref})'
            if getattr(self, '_response_started', False):
                return  # headers already went out; the log line is all we can do
            try:
                self._send(status, {'error': message})
            except OSError:
                pass

        def do_GET(self):
            try:
                self._do_get()
            except Exception as exc:
                self._fail(exc)

        def _send(self, status, payload, kind='application/json; charset=utf-8', extra_headers=None):
            if isinstance(payload, (dict, list)):
                payload = json.dumps(payload, ensure_ascii=True).encode()
            elif isinstance(payload, str):
                payload = payload.encode('utf-8')
            extra_headers = dict(extra_headers or {})
            if 'Content-Encoding' not in extra_headers and worth_gzip(kind, len(payload)):
                extra_headers['Vary'] = 'Accept-Encoding'
                if accepts_gzip(self.headers.get('Accept-Encoding')):
                    payload = gzip.compress(payload, 5, mtime=0)
                    extra_headers['Content-Encoding'] = 'gzip'
            self.send_response(status)
            self.send_header('Content-Type', kind)
            if status != 304:
                self.send_header('Content-Length', str(len(payload)))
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

        def _send_static(self, asset):
            headers = {'Cache-Control': asset.cache, 'ETag': asset.etag}
            if asset.gz is not None:
                headers['Vary'] = 'Accept-Encoding'
            if etag_matches(self.headers.get('If-None-Match'), asset.etag):
                self._send(304, b'', asset.kind, headers)
            elif asset.gz is not None and accepts_gzip(self.headers.get('Accept-Encoding')):
                self._send(200, asset.gz, asset.kind, {**headers, 'Content-Encoding': 'gzip'})
            else:
                self._send(200, asset.raw, asset.kind, headers)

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

        def _do_get(self):
            if not self._guard():
                return
            if self.path in STATIC_ASSETS:
                self._send_static(STATIC_ASSETS[self.path])
            elif self.path in routes_get.GET_ROUTES:
                if self._auth():
                    self._send(200, routes_get.GET_ROUTES[self.path](get_ctx))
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
            elif self.path.startswith('/api/dl/'):
                ticket = self.path[len('/api/dl/'):]
                with stream_lock:
                    entry = stream_tickets.get(ticket)
                if not entry or entry[3] < time.monotonic() or entry[2] or not entry[0].is_file():
                    self._send(404, {'error': 'Download expired or not found'})
                    return
                try:
                    self._send_file(entry[0])
                except (BrokenPipeError, ConnectionResetError):
                    pass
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
                core_route = routes_core.POST_ROUTES.get(self.path)
                if core_route is not None:
                    core_route(self, data, core_ctx)
                    return
                self._send(404, {'error': 'Not found'})
            except Exception as exc:
                self._fail(exc)

    server = BoundedServer((host, port), Handler)
    actual_port = server.server_port
    defaults = {f'localhost:{actual_port}', f'127.0.0.1:{actual_port}'}
    if host not in {'0.0.0.0', '::', ''}:
        defaults.add(f'{host.lower()}:{actual_port}')
    server.allowed_hosts = {value.lower() for value in (allowed_hosts or defaults)}

    def on_stopping():
        """Called on SIGTERM: systemd kills ffmpeg, rclone and the others at the same moment."""
        for runner in resumable:
            runner.close()

    server.on_stopping = on_stopping
    return server
