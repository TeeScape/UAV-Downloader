import time
import os
import http.client
import json
import threading
from urllib.parse import urlsplit

from uav_downloader.web import metrics
from uav_downloader.web.queue import QueueManager
from uav_downloader.web.server import make_server

TOKEN = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"


def _get(base, path, **headers):
    parsed = urlsplit(base)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    try:
        conn.request("GET", path, headers={"Host": parsed.netloc, **headers})
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def test_system_metrics_endpoint_requires_auth_and_returns_stats(tmp_path):
    dl = tmp_path / "downloads"
    st = tmp_path / "state"
    dl.mkdir()
    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_port}"
    try:
        assert _get(base, "/api/system")[0] == 401
        status, raw = _get(base, "/api/system", Authorization="Bearer " + TOKEN)
        assert status == 200
        data = json.loads(raw)
        assert set(data) == {
            "cpu_pct", "load1", "cores", "mem_used", "mem_total", "mem_pct",
            "disk_free", "disk_total", "disk_used_pct", "disk_warning", "active_tasks",
            "disk_growth_per_day", "disk_full_in_hours",
        }
        assert isinstance(data["active_tasks"], list)
        assert isinstance(data["disk_warning"], bool)
        assert data["cores"] >= 1
        assert data["disk_total"] > 0
    finally:
        srv.shutdown()
        srv.server_close()
        q.close()


def test_temp_cleanup_endpoint_scans_and_cleans_safely(tmp_path):
    dl = tmp_path / "downloads"
    st = tmp_path / "state"
    dl.mkdir()
    # Create orphaned temp artifacts and a real video that must be preserved
    ckpt = dl / "Actress" / ".VIDEO.dm_ckpt_abc123"
    ckpt.mkdir(parents=True)
    (ckpt / "chunk_000.mp4").write_bytes(b"123456")
    part = dl / "Actress" / "unfinished.mp4.part"
    part.write_bytes(b"partdata")
    real_vid = dl / "Actress" / "VIDEO.mp4"
    real_vid.write_bytes(b"keep-me")
    old = time.time() - 3600  # temp files touched recently are left alone
    os.utime(part, (old, old))
    live = dl / "Actress" / ".upload.abc.tmp"  # an in-flight upload
    live.write_bytes(b"uploading")

    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    parsed = urlsplit(f"http://127.0.0.1:{srv.server_port}")

    def _post(path, body):
        raw = json.dumps(body).encode("utf-8")
        conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
        try:
            conn.request("POST", path, body=raw, headers={
                "Host": parsed.netloc,
                "Authorization": "Bearer " + TOKEN,
                "Content-Type": "application/json",
                "Content-Length": str(len(raw)),
            })
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read())
        finally:
            conn.close()

    try:
        st_code, scan = _post("/api/system/cleanup", {"dry_run": True})
        assert st_code == 200
        assert scan["count"] == 2
        assert scan["total_bytes"] == 14
        assert ckpt.exists() and part.exists()

        st_code, cleaned = _post("/api/system/cleanup", {"dry_run": False})
        assert st_code == 200
        assert cleaned["removed_count"] == 2
        assert cleaned["freed_bytes"] == 14
        assert not ckpt.exists()
        assert not part.exists()
        assert real_vid.is_file()
        assert live.is_file()
    finally:
        srv.shutdown()
        srv.server_close()
        q.close()


def test_acquire_heavy_lock_serializes_and_supports_cancel():
    from uav_downloader.web.metrics import acquire_heavy_lock

    lock = threading.Lock()
    cancel1 = threading.Event()
    cancel2 = threading.Event()
    waited = []

    assert acquire_heavy_lock(lock, cancel1) is True
    # While locked, a second caller triggers on_wait and aborts when cancelled
    cancel2.set()
    assert acquire_heavy_lock(lock, cancel2, on_wait=lambda: waited.append("waiting")) is False
    assert waited == ["waiting"]
    lock.release()

    # Once released, a fresh caller acquires immediately
    cancel3 = threading.Event()
    assert acquire_heavy_lock(lock, cancel3) is True
    lock.release()


def _hls_cache(root, name, age_s):
    folder = root / "Actress" / name
    folder.mkdir(parents=True)
    for fn in ("000000.mp4", "000001.mp4.part"):
        (folder / fn).write_bytes(b"x" * 10)
    old = time.time() - age_s
    for p in (*folder.iterdir(), folder):
        os.utime(p, (old, old))
    return folder


def test_cleanup_removes_only_stale_hls_caches(tmp_path):
    stale = _hls_cache(tmp_path, ".uav-hls-aaaaaaaaaaaa-1", 4 * 86400)
    recent = _hls_cache(tmp_path, ".uav-hls-bbbbbbbbbbbb-2", 86400)
    resumed = _hls_cache(tmp_path, ".uav-hls-cccccccccccc-3", 4 * 86400)
    os.utime(resumed / "000001.mp4.part")   # one segment written just now
    video = tmp_path / "Actress" / "keep.mp4"
    video.write_bytes(b"v")
    scan = metrics.scan_temp_artifacts(tmp_path)
    assert [(i["path"], i["size_bytes"]) for i in scan["items"]] == [("Actress/" + stale.name, 20)]
    res = metrics.cleanup_temp_artifacts(tmp_path)
    assert res["removed_count"] == 1 and res["freed_bytes"] == 20 and not res["errors"]
    assert not stale.exists() and video.exists()
    assert len(list(recent.iterdir())) == len(list(resumed.iterdir())) == 2


def test_cleanup_does_not_follow_hls_symlink(tmp_path):
    outside = _hls_cache(tmp_path / "outside", ".uav-hls-dddddddddddd-4", 9 * 86400)
    root = tmp_path / "dl"
    root.mkdir()
    (root / ".uav-hls-link").symlink_to(outside, target_is_directory=True)
    assert metrics.cleanup_temp_artifacts(root)["removed_count"] == 0
    assert len(list(outside.iterdir())) == 2
