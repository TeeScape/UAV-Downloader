import http.client
import json
import threading
from urllib.parse import urlsplit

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
            "cpu_pct", "load1", "cores", "mem_used", "mem_total", "mem_pct", "disk_free", "disk_total", "active_tasks"
        }
        assert isinstance(data["active_tasks"], list)
        assert data["cores"] >= 1
        assert data["disk_total"] > 0
    finally:
        srv.shutdown()
        srv.server_close()
        q.close()
