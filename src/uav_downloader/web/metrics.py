"""Zero-dependency CPU, RAM, and Disk metrics for the authenticated Web UI."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import threading
import time

_cpu_lock = threading.Lock()
_prev_cpu: tuple[int, int] | None = None
_disk_alert_lock = threading.Lock()
TASK_RESERVE_BYTES = 3 * 1024 ** 3  # stays free when a conversion, enhancement or PikPak pull starts
_last_disk_alert_at: float = 0.0
_DISK_ALERT_COOLDOWN_S = 6 * 3600

_TEMP_DIR_PREFIXES = ('.enhance_', '.uav_tmp_')
_TEMP_FILE_PREFIXES = ('.conv_', '.uav_burn_')
_TEMP_FILE_SUFFIXES = ('.part', '.ytdl', '.tmp')
_TEMP_MIN_AGE_S = 15 * 60
# Segment caches of unfinished HLS downloads. A retry resumes from them, so only
# ones untouched for days count as leftovers.
_HLS_CACHE_PREFIX = '.uav-hls-'
_HLS_CACHE_MIN_AGE_S = 3 * 24 * 3600


def acquire_heavy_lock(lock: threading.Lock | None, cancelled: threading.Event, on_wait=None) -> bool:
    """Acquire shared heavy-job lock, polling cancellation every 0.3s while waiting."""
    if lock is None:
        return True
    if lock.acquire(blocking=False):
        return True
    if on_wait is not None:
        on_wait()
    while not cancelled.is_set():
        if lock.acquire(timeout=0.3):
            return True
    return False


def _is_temp_dir(name: str) -> bool:
    return name.startswith(_TEMP_DIR_PREFIXES) or (name.startswith('.') and '.dm_ckpt_' in name)


def _read_linux_cpu_pct() -> float | None:
    global _prev_cpu
    try:
        line = Path('/proc/stat').read_text(encoding='utf-8').splitlines()[0]
    except OSError:
        return None
    parts = line.split()
    if len(parts) < 5 or parts[0] != 'cpu':
        return None
    vals = [int(x) for x in parts[1:8]]
    idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
    total = sum(vals)
    with _cpu_lock:
        prev = _prev_cpu
        _prev_cpu = (total, idle)
    if prev is None:
        return 0.0
    dt = total - prev[0]
    di = idle - prev[1]
    if dt <= 0:
        return 0.0
    return round(max(0.0, min(100.0, (1.0 - di / dt) * 100.0)), 1)


def _read_linux_mem() -> tuple[int, int] | None:
    try:
        lines = Path('/proc/meminfo').read_text(encoding='utf-8').splitlines()
    except OSError:
        return None
    info: dict[str, int] = {}
    for line in lines:
        if ':' not in line:
            continue
        k, v = line.split(':', 1)
        num = v.strip().split()[0]
        if num.isdigit():
            info[k] = int(num) * 1024
    total = info.get('MemTotal', 0)
    avail = info.get('MemAvailable', info.get('MemFree', 0))
    if total <= 0:
        return None
    used = max(0, total - avail)
    return used, total


def _read_macos_mem() -> tuple[int, int] | None:
    try:
        total = int(subprocess.check_output(['sysctl', '-n', 'hw.memsize'], text=True, timeout=2).strip())
        vm = subprocess.check_output(['vm_stat'], text=True, timeout=2)
        page_size = 4096
        for line in vm.splitlines():
            if 'page size of' in line:
                for tok in line.split():
                    if tok.isdigit():
                        page_size = int(tok)
                        break
        pages: dict[str, int] = {}
        for line in vm.splitlines():
            if ':' in line:
                k, v = line.split(':', 1)
                v = v.strip().rstrip('.')
                if v.isdigit():
                    pages[k.strip()] = int(v)
        active = pages.get('Pages active', 0) + pages.get('Pages wired down', 0) + pages.get('Pages occupied by compressor', 0)
        used = active * page_size
        return min(total, used), total
    except Exception:
        return None


def system_metrics(download_root: Path) -> dict:
    cores = os.cpu_count() or 1
    try:
        load1 = round(os.getloadavg()[0], 2)
    except (OSError, AttributeError):
        load1 = 0.0

    cpu_pct = _read_linux_cpu_pct()
    if cpu_pct is None:
        cpu_pct = round(min(100.0, (load1 / max(1, cores)) * 100.0), 1)

    mem = _read_linux_mem() or _read_macos_mem() or (0, 0)
    mem_used, mem_total = mem
    mem_pct = round((mem_used / mem_total) * 100.0, 1) if mem_total > 0 else 0.0

    try:
        disk = shutil.disk_usage(Path(download_root).resolve())
        disk_free = disk.free
        disk_total = disk.total
    except OSError:
        disk_free = disk_total = 0

    disk_used_pct = round(((disk_total - disk_free) / disk_total) * 100.0, 1) if disk_total > 0 else 0.0
    try:
        warn_gb = float(os.environ.get('UAV_DISK_WARN_GB', '15') or 15)
    except ValueError:
        warn_gb = 15.0
    try:
        warn_pct = float(os.environ.get('UAV_DISK_WARN_PCT', '85') or 85)
    except ValueError:
        warn_pct = 85.0
    disk_warning = bool(
        disk_total > 0 and (
            disk_free < warn_gb * (1024 ** 3)
            or disk_used_pct >= warn_pct
        )
    )

    return {
        'cpu_pct': cpu_pct,
        'load1': load1,
        'cores': cores,
        'mem_used': mem_used,
        'mem_total': mem_total,
        'mem_pct': mem_pct,
        'disk_free': disk_free,
        'disk_total': disk_total,
        'disk_used_pct': disk_used_pct,
        'disk_warning': disk_warning,
    }


def require_space(folder: Path, need: float) -> None:
    """Refuse a job that would leave the disk (shared with every other site here) almost full.

    ``need`` is a guess at what the job writes. UAV_DISK_FLOOR_GB=0 turns this off, as it does
    for downloads. Unknown free space never refuses.
    """
    from .queue import _parse_disk_floor
    keep = min(_parse_disk_floor(), TASK_RESERVE_BYTES)
    if keep <= 0:
        return
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return
    if free < need + keep:
        gb = 1024 ** 3
        raise ValueError(f'Not enough disk space: {free / gb:.1f} GB free, this needs about '
                         f'{need / gb:.1f} GB and {keep / gb:.0f} GB must stay free')


def disk_advice(download_root: Path) -> str:
    """What to do about a filling disk: Temp Cleanup is no help when other programs fill it."""
    return (f'Downloads here use {_dir_size_bytes(Path(download_root)) / 1e9:.1f} GB. If that is not much, '
            'something else on the server is filling the disk; otherwise free space or run Temp Cleanup.')


def check_disk_alert(metrics: dict, notifier, download_root: Path) -> bool:
    """Send a cooldown-guarded webhook alert when disk space is critically low."""
    global _last_disk_alert_at
    if not metrics.get('disk_warning'):
        with _disk_alert_lock:
            _last_disk_alert_at = 0.0
        return False
    if notifier is None:
        return False
    now = time.monotonic()
    with _disk_alert_lock:
        if _last_disk_alert_at and (now - _last_disk_alert_at) < _DISK_ALERT_COOLDOWN_S:
            return False
        _last_disk_alert_at = now
    free_gb = round(float(metrics.get('disk_free') or 0) / (1024 ** 3), 1)
    used_pct = metrics.get('disk_used_pct', 0.0)
    notifier.notify(
        'disk_warning',
        'Low Disk Space Warning',
        f'Free disk space is {free_gb} GB ({used_pct}% used). {disk_advice(download_root)}',
    )
    return True


def _dir_size_bytes(path: Path) -> int:
    total = 0
    try:
        for dirpath, _dirnames, filenames in os.walk(path, followlinks=False):
            for fn in filenames:
                fp = Path(dirpath) / fn
                try:
                    if not fp.is_symlink():
                        total += fp.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _newest_mtime(path: Path) -> float:
    """Latest change in a flat cache folder; unreadable counts as just changed."""
    try:
        newest = path.stat().st_mtime
        with os.scandir(path) as entries:
            for entry in entries:
                newest = max(newest, entry.stat(follow_symlinks=False).st_mtime)
        return newest
    except OSError:
        return time.time()


def scan_temp_artifacts(download_root: Path) -> dict:
    """Find orphaned checkpoints, enhance/convert temp files, .part files and stale HLS caches."""
    root = Path(download_root).resolve()
    items: list[dict] = []
    total_bytes = 0
    if not root.is_dir():
        return {'count': 0, 'total_bytes': 0, 'items': []}

    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        cur = Path(dirpath)
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            dp = cur / d
            if dp.is_symlink():
                continue
            is_hls = d.startswith(_HLS_CACHE_PREFIX)
            if is_hls and time.time() - _newest_mtime(dp) < _HLS_CACHE_MIN_AGE_S:
                continue  # still resumable: leave its .part files alone too
            if is_hls or _is_temp_dir(d):
                sz = _dir_size_bytes(dp)
                total_bytes += sz
                items.append({
                    'path': dp.relative_to(root).as_posix(),
                    'kind': 'dir',
                    'size_bytes': sz,
                })
            else:
                kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fn in sorted(filenames):
            fp = cur / fn
            if fp.is_symlink():
                continue
            if fn.startswith(_TEMP_FILE_PREFIXES) or fn.lower().endswith(_TEMP_FILE_SUFFIXES):
                try:
                    st = fp.stat()
                except OSError:
                    continue
                # Something is still writing it (a browser upload streams into
                # .upload.*.tmp with no runner): leave recently touched files.
                if time.time() - st.st_mtime < _TEMP_MIN_AGE_S:
                    continue
                sz = st.st_size
                total_bytes += sz
                items.append({
                    'path': fp.relative_to(root).as_posix(),
                    'kind': 'file',
                    'size_bytes': sz,
                })

    return {
        'count': len(items),
        'total_bytes': total_bytes,
        'items': items,
    }


def cleanup_temp_artifacts(download_root: Path, *, dry_run: bool = False) -> dict:
    """Scan and optionally delete orphaned temporary directories and files inside ``download_root``."""
    root = Path(download_root).resolve()
    scan = scan_temp_artifacts(root)
    if dry_run:
        return {
            'dry_run': True,
            'removed_count': 0,
            'freed_bytes': 0,
            **scan,
        }

    removed = 0
    freed = 0
    errors: list[str] = []
    for item in scan['items']:
        target = (root / item['path']).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            continue
        try:
            if item['kind'] == 'dir' and target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
                removed += 1
                freed += int(item['size_bytes'])
            elif item['kind'] == 'file' and target.is_file() and not target.is_symlink():
                target.unlink()
                removed += 1
                freed += int(item['size_bytes'])
        except OSError as exc:
            errors.append(f"{item['path']}: {exc}")

    after = scan_temp_artifacts(root)
    return {
        'dry_run': False,
        'removed_count': removed,
        'freed_bytes': freed,
        'remaining_count': after['count'],
        'remaining_bytes': after['total_bytes'],
        'errors': errors,
    }
