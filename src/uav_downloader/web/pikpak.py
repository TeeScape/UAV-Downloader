"""PikPak browser and background pull-to-subtitle worker via the `pikpak` CLI.

Adapted from convertor/backend/core/pikpak.py and pikpaktool.py:
never touches credentials directly; relies on the logged-in `pikpak` binary.
"""
from __future__ import annotations

import hashlib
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

from .library import PHOTO_EXTENSIONS, VIDEO_EXTENSIONS, sanitize_segment
from .drive_target import DriveFileExists, drive_args, drive_join, drive_parts, drive_reason
from .errors import get_logger, log_failure, public_error
from .metrics import require_space
from .photo_batch import PhotoBatch
from .runner_pause import ExportStep, RetryingRunner

_log = get_logger('web.pikpak')

ID_RE = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_EXT_RE = re.compile(r'\.[a-z0-9]{1,8}')
TOKEN_RE = re.compile(r'^[A-Za-z0-9_.=-]{1,512}$')
CLI_TIMEOUT_S = 60
MAX_FOLDER_FILES = 1000  # each one is a queued task, saved for a restart
MAX_FOLDER_LISTINGS = 500


def cli_bin() -> str:
    return (
        os.environ.get('UAV_PIKPAK_CLI', '').strip()
        or os.environ.get('CONVERTOR_PIKPAK', '').strip()
        or 'pikpak'
    )


def available() -> bool:
    return shutil.which(cli_bin()) is not None


def check_id(value: str, *, allow_empty: bool = False) -> str:
    text = str(value or '').strip()
    if allow_empty and not text:
        return ''
    if not ID_RE.match(text):
        raise ValueError('Invalid PikPak file or folder ID')
    return text


def cli_reason(stderr: str) -> str:
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    for line in lines:
        if line.startswith('Reason:'):
            return line.split(':', 1)[1].strip()
    return lines[-1] if lines else 'Unknown PikPak CLI error'


def run_cli(*args: str, timeout: float = CLI_TIMEOUT_S) -> str:
    if not available():
        raise ValueError('PikPak CLI is not installed on this server')
    proc = subprocess.run(
        [cli_bin(), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        timeout=timeout,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode('utf-8', 'replace')
        raise ValueError(f'PikPak: {cli_reason(err)}')
    return proc.stdout.decode('utf-8', 'replace')


def parse_listing(raw: str) -> dict[str, Any]:
    data = json.loads(raw or '{}')
    items = []
    for entry in data.get('files') or []:
        folder = str(entry.get('kind', '')).endswith('folder')
        try:
            size = int(entry.get('size') or 0)
        except (TypeError, ValueError):
            size = 0
        items.append({
            'id': str(entry.get('id', '')),
            'name': str(entry.get('name', '')),
            'kind': 'folder' if folder else 'file',
            'size': 0 if folder else size,
            'mime': str(entry.get('mime_type') or ''),
            'modified': str(entry.get('modified_time') or ''),
        })
    items.sort(key=lambda i: (i['kind'] != 'folder', i['name'].lower()))
    return {'items': items, 'next': str(data.get('next_page_token') or '')}


def list_folder(folder_id: str = '', token: str = '') -> dict[str, Any]:
    args = ['ls']
    if folder_id:
        args.append(check_id(folder_id))
    args += ['--raw', '-l', '100']
    if token:
        if not TOKEN_RE.match(token):
            raise ValueError('Invalid PikPak page token')
        args += ['-t', token]
    return parse_listing(run_cli(*args))


def get_info(file_id: str) -> dict[str, Any]:
    fid = check_id(file_id)
    data = json.loads(run_cli('get', fid, '--raw') or '{}')
    try:
        size = int(data.get('size') or 0)
    except (TypeError, ValueError):
        size = 0
    return {
        'id': str(data.get('id', fid)),
        'name': str(data.get('name', '')),
        'kind': 'folder' if str(data.get('kind', '')).endswith('folder') else 'file',
        'size': size,
        'mime': str(data.get('mime_type') or ''),
    }


def sendable_name(name: str, mime: str, *, keep_name: bool) -> tuple[str, bool]:
    """(safe file name, is it a picture) of a video, audio or image file; ('', False) for others."""
    raw = os.path.basename(name).strip()
    safe, own_ext = sanitize_segment(raw), os.path.splitext(raw)[1].lower()
    if not _EXT_RE.fullmatch(own_ext):
        own_ext = ''
    if len(raw) > 180:  # cut: keep the extension, and tell names apart that differ only at the end
        mark = hashlib.sha256(raw.encode('utf-8', 'surrogatepass')).hexdigest()[:8]
        safe = f"{safe[:160].rstrip(' .')}~{mark}{own_ext}"
    ext = Path(safe).suffix.lower()
    if ext in VIDEO_EXTENSIONS:
        return safe, False
    if mime.startswith(('video/', 'audio/')):
        return (safe if keep_name and own_ext else safe + '.mp4'), False
    if own_ext not in PHOTO_EXTENSIONS:
        return '', False
    return safe, True


def _folder_segment(name: str) -> str:
    cleaned = re.sub(r'[/\x00-\x1f\x7f]', '_', name)[:180].strip()
    return '_' if cleaned in {'', '.', '..'} else cleaned


def _bytes_on_disk(path: Path) -> int:
    best = 0
    for candidate in [path, *path.parent.glob(path.name + '*')]:
        try:
            best = max(best, candidate.stat().st_size)
        except OSError:
            pass
    return best


class PikPakPullRunner(RetryingRunner):
    """Queued background PikPak -> VPS downloader with optional convert/upscale/sub/export."""

    KIND = 'pikpak'

    def __init__(
        self,
        root: Path,
        subtitle_runner,
        *,
        convert_runner=None,
        enhance_runner=None,
        export_runner=None,
        notifier=None,
        history=None,
        task_store=None,
    ):
        self.root = Path(root).resolve()
        self._subtitle_runner = subtitle_runner
        self._convert_runner = convert_runner
        self._enhance_runner = enhance_runner
        self._export_runner = export_runner
        self._notifier = notifier
        self._history = history
        self._photos = PhotoBatch(self.KIND, notifier, history)
        self._init_resume(task_store)
        # Called with the Drive path of each video streamed to Google Drive.
        self.on_uploaded: Callable[[str], None] = lambda remote_path: None
        self._lock = threading.RLock()
        self._state: dict[str, Any] = {'status': 'idle', 'queued': 0}
        self._queue: list[dict[str, Any]] = []
        self._thread: threading.Thread | None = None
        self._cancelled = threading.Event()
        self._active_proc: Any = None

    def _save_item(self, item: dict[str, Any]) -> dict[str, Any]:
        return dict(item)

    def _restore_item(self, saved: dict[str, Any]) -> None:
        # No enqueue(): it asks PikPak about the file, which would hold up the start.
        for key in ('id', 'name', 'folder', 'size', 'subtitle_mode'):
            saved[key]  # KeyError here, not later in the worker
        self._submit(saved)

    def cancel(self) -> dict[str, Any]:
        with self._lock:
            self._queue.clear()  # not _waiting: those failed, and nobody was told yet
            self._cancelled.set()
            self._current = None  # a cancelled task must not come back after a restart
            self._persist_locked()
            proc = self._active_proc
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
        return self.snapshot()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            snap = dict(self._state)
            snap['queued'] = len(self._queue)
            return snap

    def enqueue(
        self,
        file_id: str,
        *,
        folder: str = '',
        subtitle_mode: str = 'th',
        convert_preset: str = 'none',
        enhance_preset: str = 'none',
        export_dest: str = 'none',
        export_folder: str = '',
        delete_source: bool = False,
        delete_after_export: bool = False,
        direct_gdrive: bool = False,
    ) -> dict[str, Any]:
        from .converter import CONVERT_PRESETS
        from .enhance import ENHANCE_PRESETS

        if subtitle_mode not in {'none', 'th', 'ja', 'en', 'zh', 'all'}:
            raise ValueError('Unsupported subtitle language')
        convert_preset = str(convert_preset or 'none').strip()
        if convert_preset != 'none' and convert_preset not in CONVERT_PRESETS:
            raise ValueError('Unsupported convert preset')
        enhance_preset = str(enhance_preset or 'none').strip()
        if enhance_preset == 'remove_watermark' or (enhance_preset != 'none' and enhance_preset not in ENHANCE_PRESETS):
            raise ValueError('Unsupported enhance preset')
        export_dest = str(export_dest or 'none').strip().lower()
        if export_dest not in {'none', 'pikpak', 'gdrive', 'both'}:
            raise ValueError('Unsupported export destination')

        info = get_info(file_id)
        if info['kind'] != 'file':
            raise ValueError('Please select a file, not a folder')
        safe_name, image = sendable_name(info['name'] or f'{file_id}.mp4', info['mime'], keep_name=direct_gdrive)
        if not safe_name:
            raise ValueError('Selected PikPak file is not a video, audio or image file')
        if image:  # video steps do not apply; the file is only copied
            subtitle_mode = convert_preset = enhance_preset = 'none'
            delete_source = False

        export_folder = str(export_folder or '')
        if not export_folder.strip():
            export_folder = ''
        if direct_gdrive:  # a folder path inside export_folder: picture sets reuse names like 001.jpg
            cleaned_folder = '/'.join(drive_parts(folder))
            drive_parts(export_folder)
        else:
            cleaned_folder = sanitize_segment(folder) if str(folder or '').strip() else ''
        item = {
            'id': info['id'],
            'name': safe_name,
            'size': max(1, int(info['size'] or 0)),
            'folder': cleaned_folder,
            'subtitle_mode': subtitle_mode,
            'convert_preset': convert_preset,
            'enhance_preset': enhance_preset,
            'export_dest': export_dest,
            'export_folder': export_folder,
            'delete_source': bool(delete_source),
            'delete_after_export': bool(delete_after_export),
            'direct_gdrive': bool(direct_gdrive),
            'image': image,
        }
        if item['direct_gdrive']:
            # Streams PikPak -> Drive; nothing touches local disk, so the
            # local pipeline steps cannot apply.
            item.update(subtitle_mode='none', convert_preset='none', enhance_preset='none',
                        export_dest='gdrive', delete_source=False, delete_after_export=False)

        return self._submit(item)

    def enqueue_folder(self, folder_id: str, *, folder: str = '', export_folder: str = '') -> dict[str, Any]:
        """Send every video, audio and image file in a PikPak folder, subfolders included, to Drive.

        ``folder`` is the path under ``export_folder`` that the content goes to. The worker reads
        the PikPak folder, so a large one does not hold up the request.
        """
        if not check_id(folder_id):  # '' would be the whole PikPak
            raise ValueError('Invalid PikPak file or folder ID')
        info = get_info(folder_id)
        if info['kind'] != 'folder':
            raise ValueError('Please select a folder')
        export_folder = export_folder if export_folder.strip() else ''
        drive_parts(export_folder)
        return self._submit({
            'id': info['id'], 'name': info['name'] or info['id'], 'size': 1, 'folder': '/'.join(drive_parts(folder)),
            'subtitle_mode': 'none', 'export_dest': 'gdrive', 'export_folder': export_folder,
            'direct_gdrive': True, 'tree': True,
        })

    def _folder_files(self, item: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
        """(queue items for the files to send, how many other files there are)."""
        files: list[dict[str, Any]] = []
        skipped = listings = 0
        todo, seen = [(item['id'], item['folder'])], {item['id']}
        while todo:
            folder_id, path = todo.pop(0)
            token = ''
            while True:
                if self._cancelled.is_set() or self._closing.is_set():
                    raise ValueError('Cancelled by user')
                listings += 1
                if listings > MAX_FOLDER_LISTINGS:
                    raise ValueError('This folder is too large. Send its subfolders one at a time.')
                page = list_folder(folder_id, token)
                for entry in page['items']:
                    if entry['kind'] == 'folder':
                        if entry['id'] and entry['id'] not in seen:
                            seen.add(entry['id'])
                            todo.append((entry['id'], '/'.join(p for p in (path, _folder_segment(entry['name'])) if p)))
                        continue
                    try:
                        name, image = sendable_name(entry['name'], entry['mime'], keep_name=True)
                    except ValueError:
                        name = ''
                    if not name:
                        skipped += 1
                        continue
                    files.append({
                        'id': check_id(entry['id']), 'name': name, 'size': max(1, entry['size']), 'folder': path,
                        'subtitle_mode': 'none', 'export_dest': 'gdrive', 'export_folder': item['export_folder'],
                        'direct_gdrive': True, 'image': image,
                    })
                if len(files) > MAX_FOLDER_FILES:
                    raise ValueError(f'More than {MAX_FOLDER_FILES:,} files. Send its subfolders one at a time.')
                with self._lock:
                    self._state['found'] = len(files)
                token = page['next']
                if not token:
                    break
        return files, skipped

    def _leave_out_sent(self, item: dict[str, Any], files: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The files without those that are on Drive already, same name and size.

        Only a shortcut for sending a folder again: a file missed here is found by its own copy.
        """
        from .converter import default_cloud_folder, drive_sizes
        base = item['export_folder'] or default_cloud_folder('gdrive')
        new: list[dict[str, Any]] = []
        there: dict[str, dict[str, set[int]]] = {}
        try:
            if drive_sizes(drive_join(base, item['folder'])) is None:
                return files  # a first send: nothing to look for
            for file in files:
                if self._cancelled.is_set() or self._closing.is_set():
                    raise ValueError('Cancelled by user')
                where = drive_join(base, file['folder'])
                if where not in there:
                    there[where] = drive_sizes(where) or {}
                if file['size'] not in there[where].get(file['name'], ()):
                    new.append(file)
                elif not file['image']:
                    self.on_uploaded(drive_join(where, file['name']))
        except ValueError as exc:
            if self._cancelled.is_set() or self._closing.is_set():
                raise
            log_failure(_log, 'Looking for files already on Drive failed', exc, traceback=False)
            return files
        return new

    def _queue_folder(self, item: dict[str, Any]) -> None:
        """Replace a queued folder by its files, or by nothing when it cannot be read whole."""
        with self._lock:
            self._state['phase'] = 'folder'
        try:
            files, skipped = self._folder_files(item)
            if not files:
                raise ValueError('No video, audio or image files in this folder')
            found = len(files)
            files = self._leave_out_sent(item, files)
            already = found - len(files)
            with self._lock:
                if self._cancelled.is_set():
                    raise ValueError('Cancelled by user')
                self._queue[:0] = files
                self._current = None  # saved together with its files: a restart must not queue them twice
                self._persist_locked()
                self._state.update(status='completed', percent=100, already=already, finished_at=int(time.time()))
            if self._history:
                self._history.record(self.KIND, 'completed', item['name'], detail=(
                    f"Folder → Google Drive: {len(files)} file{'' if len(files) == 1 else 's'} queued"
                    + (f' · {already} already there' if already else '')
                    + (f' · {skipped} of other types skipped' if skipped else '')))
        except Exception as exc:
            if self._stopping():
                return
            cancelled = self._cancelled.is_set()
            reason = 'Cancelled by user' if cancelled else public_error(exc, 'Reading the PikPak folder failed')
            if not cancelled and (isinstance(exc, subprocess.TimeoutExpired) or reason.startswith('PikPak:')) \
                    and self._wait_for_retry(item, exc, reason):
                log_failure(_log, 'Reading a PikPak folder failed, trying again later', exc, traceback=False)
                return
            with self._lock:
                self._state.update(status='cancelled' if cancelled else 'failed', error=reason, finished_at=int(time.time()))
            if not cancelled:
                log_failure(_log, 'Reading a PikPak folder failed', exc, traceback=False)
                if self._notifier:
                    self._notifier.notify('failed', 'PikPak folder was not sent', f"{item['name']}: {reason}")
            if self._history:
                self._history.record(self.KIND, 'cancelled' if cancelled else 'failed', item['name'], detail=reason)

    def _submit(self, item: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if self._still_waiting_locked(item):
                return self.snapshot()
            # Sent again by hand: that takes the place of the waiting try.
            self._waiting = [i for i in self._waiting if any(
                i.get(k) != item.get(k) for k in ('id', 'folder', 'export_folder', 'direct_gdrive', 'tree'))]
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
            'id': item['id'],
            'name': item['name'],
            'size': item['size'],
            'downloaded': 0,
            'percent': 0,
            'subtitle_mode': item['subtitle_mode'],
            'convert_preset': item.get('convert_preset', 'none'),
            'enhance_preset': item.get('enhance_preset', 'none'),
            'export_dest': item.get('export_dest', 'none'),
            'started_at': int(time.time()),
            'error': '',
        }
        self._thread = threading.Thread(
            target=self._worker,
            args=(item,),
            daemon=True,
            name='uav-web-pikpak',
        )
        self._worker_thread = self._thread
        self._thread.start()

    def _worker(self, first_item: dict[str, Any]) -> None:
        current: dict[str, Any] | None = first_item
        while current is not None:
            try:
                self._download_one(current)
            except Exception as exc:  # never let the worker die with status 'running'
                ref = log_failure(_log, 'pikpak worker crashed', exc)
                with self._lock:
                    self._state['status'] = 'failed'
                    self._state['stage'] = 'failed'
                    self._state['error'] = f'Internal error ({type(exc).__name__}, ref {ref})'
            with self._lock:
                if self._finish_locked():
                    nxt = self._next_locked()
                    self._state = {
                        'status': 'running',
                        'id': nxt['id'],
                        'name': nxt['name'],
                        'size': nxt['size'],
                        'downloaded': 0,
                        'percent': 0,
                        'subtitle_mode': nxt['subtitle_mode'],
                        'convert_preset': nxt.get('convert_preset', 'none'),
                        'enhance_preset': nxt.get('enhance_preset', 'none'),
                        'export_dest': nxt.get('export_dest', 'none'),
                        'started_at': int(time.time()),
                        'error': '',
                    }
                    current = nxt
                else:
                    current = None
                    self._worker_thread = None  # decided to exit, under the lock
                self._persist_locked()
                if current is None or not current.get('image'):
                    self._photos.flush()

    def _direct_to_gdrive(self, item: dict[str, Any]) -> None:
        from .converter import _PCT_RE, check_drive_folder, default_cloud_folder, gdrive_remote, on_drive, rclone_bin
        image = bool(item.get('image'))
        where = 'Google Drive'
        try:
            folder = drive_join(item.get('export_folder') or default_cloud_folder('gdrive'), item['folder'])
            target = drive_join(folder, item['name'])
            where = f"{gdrive_remote()}:{'/'.join(drive_parts(folder))}"
            check_drive_folder(folder)
            raw = run_cli('download', item['id'], '--url-only')
            url = next((ln.strip() for ln in reversed(raw.splitlines()) if ln.strip().startswith('https://')), '')
            if not url:
                raise ValueError('PikPak did not return a download link')
            dest = f"{gdrive_remote()}:{'/'.join(drive_parts(target))}"
            proc = subprocess.Popen(
                [rclone_bin(), 'copyurl', url, *drive_args(gdrive_remote(), target), '--no-clobber',
                 '--stats', '1s', '--stats-one-line', '--stats-log-level', 'NOTICE', '--log-level', 'NOTICE'],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                text=True, errors='replace')
            with self._lock:
                self._active_proc = proc
                self._state['phase'] = 'direct_gdrive'
            tail: list[str] = []
            assert proc.stderr is not None
            for line in proc.stderr:
                text = line.strip()
                if not text:
                    continue
                tail.append(text.replace(url, '<link>'))
                del tail[:-12]
                hits = _PCT_RE.findall(text)
                if hits:
                    pct = min(99, int(hits[-1]))
                    with self._lock:
                        self._state['percent'] = pct
                        self._state['downloaded'] = int(item['size'] * pct / 100)
            proc.wait()
            with self._lock:
                self._active_proc = None
            if self._cancelled.is_set():
                raise ValueError('Cancelled by user')
            already = False
            if proc.returncode != 0:
                if not any('already exist' in line for line in tail):
                    raise ValueError('PikPak → Drive failed: ' + drive_reason(tail, proc.returncode))
                if not on_drive(folder, item['name'], item['size']):
                    raise DriveFileExists
                already = True  # sent before: not a failure
            with self._lock:
                self._state.update(already=already, status='completed', percent=100, downloaded=item['size'],
                                   path=dest, finished_at=int(time.time()))
            if image:
                if already:
                    self._photos.already(where, item['name'])
                else:
                    self._photos.sent(where, item['name'], item['size'])
                return
            self.on_uploaded(target)
            if self._history:
                self._history.record('pikpak', 'completed', item['name'], size=0 if already else item['size'],
                                     detail=('Already on Google Drive: ' if already else 'PikPak → ') + dest)
            if self._notifier and not already:
                self._notifier.notify('completed', 'PikPak → Google Drive done', dest)
        except Exception as exc:
            if self._stopping():
                return
            cancelled = self._cancelled.is_set()
            if not cancelled and self._wait_for_retry(item, exc, public_error(exc, 'PikPak → Drive failed'), image=image):
                with self._lock:
                    self._active_proc = None
                log_failure(_log, 'PikPak → Google Drive failed, trying again later', exc, traceback=False)
                return
            with self._lock:
                self._active_proc = None
                self._state.update(status='cancelled' if cancelled else 'failed',
                                   error='Cancelled by user' if cancelled else public_error(exc, 'PikPak → Drive failed'),
                                   finished_at=int(time.time()))
            if not cancelled:
                log_failure(_log, 'PikPak → Google Drive failed', exc, traceback=False)
            if image:
                if cancelled:
                    self._photos.cancelled(where, item['name'])
                else:
                    self._photos.failed(where, item['name'], public_error(exc, type(exc).__name__))
                return
            if self._notifier and not cancelled:
                self._notifier.notify('failed', 'PikPak → Google Drive failed', f"{item['name']}: {public_error(exc, type(exc).__name__)}")
            if self._history:
                self._history.record('pikpak', 'cancelled' if cancelled else 'failed', item['name'],
                                     detail='Cancelled by user' if cancelled else public_error(exc, type(exc).__name__, limit=200))

    def _download_one(self, item: dict[str, Any]) -> None:
        if item.get('tree'):
            self._queue_folder(item)
            return
        if item.get('direct_gdrive'):
            self._direct_to_gdrive(item)
            return
        dest_dir = (self.root / item['folder']).resolve() if item['folder'] else self.root
        if not dest_dir.is_relative_to(self.root):
            raise ValueError('Destination folder escapes download root')
        dest_dir.mkdir(parents=True, exist_ok=True)
        partial = str(item.pop('partial', '') or '')
        if partial and (self.root / partial).resolve().parent == dest_dir:
            (self.root / partial).unlink(missing_ok=True)  # cut off by a restart: looks whole, is not
        out = dest_dir / item['name']
        if out.exists():
            out = dest_dir / f"{out.stem}_{int(time.time())}{out.suffix}"

        size = item['size']
        where = 'server: ' + (item['folder'] or 'downloads')
        with self._lock:
            item['partial'] = out.relative_to(self.root).as_posix()
            self._persist_locked()
        err_file = tempfile.TemporaryFile(mode='w+b')
        try:
            require_space(dest_dir, size or 0)
            proc = subprocess.Popen(
                [cli_bin(), 'download', item['id'], '-o', str(out)],
                stdout=subprocess.DEVNULL,
                stderr=err_file,
                stdin=subprocess.DEVNULL,
            )
            with self._lock:
                self._active_proc = proc
            while proc.poll() is None:
                if self._cancelled.is_set():
                    try:
                        proc.terminate()
                        proc.wait(timeout=5)
                    except Exception:
                        try:
                            proc.kill()
                            proc.wait(timeout=2)
                        except Exception:
                            pass
                    break
                time.sleep(0.5)
                got = _bytes_on_disk(out)
                pct = min(99, int((got / size) * 100)) if size else 0
                with self._lock:
                    self._state['downloaded'] = got
                    self._state['percent'] = pct
            with self._lock:
                self._active_proc = None
            if self._cancelled.is_set():
                try:
                    if out.is_file():
                        out.unlink()
                except OSError:
                    pass
                raise ValueError('Cancelled by user')
            err_file.seek(0)
            err = err_file.read(65536).decode('utf-8', 'replace')
            if proc.returncode != 0 or not out.is_file():
                raise ValueError(f'PikPak download failed: {cli_reason(err)}')

            with self._lock:
                item.pop('partial', None)  # complete: a restart must not delete it
                self._persist_locked()
            rel_path = out.relative_to(self.root).as_posix()
            conv_preset = item.get('convert_preset', 'none')
            enh_preset = item.get('enhance_preset', 'none')
            sub_mode = item.get('subtitle_mode', 'none')
            exp_dest = item.get('export_dest', 'none')
            exp_folder = item.get('export_folder', '')
            del_src = bool(item.get('delete_source', False))
            del_after = bool(item.get('delete_after_export', False))

            if conv_preset != 'none' and self._convert_runner is not None:
                self._convert_runner.enqueue(
                    rel_path,
                    conv_preset,
                    delete_source=del_src,
                    then_enhance=enh_preset,
                    then_subtitle=sub_mode,
                    export_dest=exp_dest,
                    export_folder=exp_folder,
                    delete_after_export=del_after,
                )
            else:
                export_now = True
                if sub_mode != 'none' and self._subtitle_runner is not None:
                    on_done = None
                    if enh_preset == 'none' and exp_dest != 'none' and self._export_runner is not None:
                        on_done = ExportStep(self._export_runner, exp_dest, exp_folder, del_after, rel_path)
                    self._subtitle_runner.start(rel_path, sub_mode, on_done=on_done)
                    export_now = on_done is None
                if enh_preset != 'none' and self._enhance_runner is not None:
                    cb = None
                    if exp_dest != 'none' and self._export_runner is not None:
                        cb = ExportStep(self._export_runner, exp_dest, exp_folder, del_after)
                    self._enhance_runner.enqueue(rel_path, enh_preset, preview=False, on_complete=cb)
                elif export_now and exp_dest != 'none' and self._export_runner is not None:
                    self._export_runner.enqueue(
                        rel_path, exp_dest, remote_folder=exp_folder,
                        include_subtitles=True, delete_after_export=del_after,
                    )
            out_sz = out.stat().st_size
            with self._lock:
                self._state.update({
                    'status': 'completed',
                    'downloaded': out_sz,
                    'percent': 100,
                    'path': rel_path,
                    'finished_at': int(time.time()),
                })
            if item.get('image'):
                self._photos.sent(where, item['name'], out_sz)
            elif self._history:
                self._history.record('pikpak', 'completed', rel_path, detail='Pulled from PikPak', size=out_sz)
        except Exception as exc:
            if self._stopping():
                return
            cancelled = self._cancelled.is_set()
            cut = item.pop('partial', '')
            if cut:  # it would pass for a whole video in the Library
                (self.root / cut).unlink(missing_ok=True)
            # Once the file is here, only a later step failed: no reason to download it again.
            if cut and not cancelled and self._wait_for_retry(
                    item, exc, public_error(exc, 'PikPak download failed'), image=bool(item.get('image'))):
                with self._lock:
                    self._active_proc = None
                log_failure(_log, 'PikPak Pull failed, trying again later', exc, traceback=False)
                return
            with self._lock:
                self._active_proc = None
                self._state.update({
                    'status': 'cancelled' if cancelled else 'failed',
                    'error': 'Cancelled by user' if cancelled else public_error(exc, 'PikPak download failed'),
                    'finished_at': int(time.time()),
                })
            if not cancelled:
                log_failure(_log, 'PikPak Pull failed', exc, traceback=False)
            if item.get('image'):
                if cancelled:
                    self._photos.cancelled(where, item['name'])
                else:
                    self._photos.failed(where, item['name'], public_error(exc, type(exc).__name__))
                return
            if self._notifier and not cancelled:
                self._notifier.notify('failed', 'PikPak Pull failed', f"{item['name']}: {public_error(exc, type(exc).__name__)}")
            if self._history:
                self._history.record(
                    'pikpak', 'cancelled' if cancelled else 'failed', item['name'],
                    detail='Cancelled by user' if cancelled else public_error(exc, type(exc).__name__, limit=200),
                )
        finally:
            try:
                err_file.close()
            except OSError:
                pass
