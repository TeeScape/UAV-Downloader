import http.client
import json
import threading
from urllib.parse import urlsplit

from uav_downloader.web.library import find_cover, scan_library, video_code
from uav_downloader.web.queue import QueueManager
from uav_downloader.web.server import make_server

TOKEN = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"


def _get(base, path, **headers):
    parsed = urlsplit(base)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    try:
        conn.request("GET", path, headers={"Host": parsed.netloc, **headers})
        resp = conn.getresponse()
        return resp.status, resp.read(), dict(resp.getheaders())
    finally:
        conn.close()


def test_video_code():
    assert video_code("SSIS-123 Title.mp4") == "SSIS-123"
    assert video_code("ssis123.mp4") == "SSIS-123"
    assert video_code("WANZ-230-UNCENSORED-LEAK x.mp4") == "WANZ-230"
    assert video_code("fc2ppv-123456.mp4") == "FC2-PPV-123456"
    assert video_code("holiday video.mp4") == ""


def test_find_cover_falls_back_to_original(tmp_path):
    names = {"ABC-001 t.jpg", "ABC-001 t.demosaic.mp4"}
    assert find_cover(tmp_path, "ABC-001 t.demosaic", names) == "ABC-001 t.jpg"
    assert find_cover(tmp_path, "XYZ-9", names) is None


def test_scan_sets_code_and_cover(tmp_path):
    (tmp_path / "A").mkdir()
    (tmp_path / "A" / "ABC-001 t.mp4").write_bytes(b"v")
    (tmp_path / "A" / "ABC-001 t.jpg").write_bytes(b"\xff\xd8jpg")
    (tmp_path / "plain.mp4").write_bytes(b"v")
    vids = {v["name"]: v for v in scan_library(tmp_path, None)["videos"]}
    assert vids["ABC-001 t.mp4"]["code"] == "ABC-001"
    assert vids["ABC-001 t.mp4"]["cover"] == "A/ABC-001 t.jpg"
    assert vids["plain.mp4"]["cover"] == ""


def test_cover_route_requires_key_and_known_id(tmp_path):
    dl, st = tmp_path / "downloads", tmp_path / "state"
    dl.mkdir()
    (dl / "ABC-001 t.mp4").write_bytes(b"v")
    (dl / "ABC-001 t.jpg").write_bytes(b"\xff\xd8jpg")
    (tmp_path / "secret.jpg").write_bytes(b"outside")
    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    try:
        status, raw, _ = _get(base, "/api/library", Authorization="Bearer " + TOKEN)
        assert status == 200
        video = json.loads(raw)["videos"][0]
        assert "cover" not in video
        url = video["cover_url"]
        assert url.startswith("/api/cover/")
        status, body, hdrs = _get(base, url)
        assert status == 200 and body == b"\xff\xd8jpg"
        assert hdrs["Content-Type"] == "image/jpeg" and "max-age" in hdrs["Cache-Control"]
        key, cid = url.split("/")[-2:]
        assert _get(base, f"/api/cover/wrongkey/{cid}")[0] == 404
        assert _get(base, f"/api/cover/{key}/{'0' * 24}")[0] == 404
        assert _get(base, f"/api/cover/{key}/../../secret.jpg")[0] in (400, 404)
    finally:
        srv.shutdown()
        srv.server_close()
