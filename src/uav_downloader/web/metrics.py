"""Zero-dependency CPU, RAM, and Disk metrics for the authenticated Web UI."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import threading

_cpu_lock = threading.Lock()
_prev_cpu: tuple[int, int] | None = None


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

    return {
        'cpu_pct': cpu_pct,
        'load1': load1,
        'cores': cores,
        'mem_used': mem_used,
        'mem_total': mem_total,
        'mem_pct': mem_pct,
        'disk_free': disk_free,
        'disk_total': disk_total,
    }
