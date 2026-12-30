"""Gzip and ETag: the UI is sent once, and big answers are compressed."""
import gzip
import http.client
import json
import threading

import pytest

from uav_downloader.web import ui
from uav_downloader.web.compress import accepts_gzip, etag_matches
from uav_downloader.web.queue import QueueManager
from uav_downloader.web.server import make_server

TOKEN = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"
AUTH = {"Authorization": "Bearer " + TOKEN}


@pytest.fixture
def get(tmp_path):
    dl = tmp_path / "downloads"
    dl.mkdir()
    for i in range(20):
        (dl / f"ABC-{i:03d} title.mp4").write_bytes(b"v")
    q = QueueManager(dl, tmp_path / "state", runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def _get(path, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
        try:
            conn.request("GET", path, headers={k.replace("_", "-"): v for k, v in headers.items()})
            resp = conn.getresponse()
            return resp.status, resp.read(), dict(resp.getheaders())
        finally:
            conn.close()

    yield _get
    srv.shutdown()
    srv.server_close()
    q.close()


@pytest.mark.parametrize("value,ok", [
    ("gzip, deflate, br", True), ("GZIP", True), ("gzip;q=0.5", True),
    ("gzip;q=0", False), ("gzip; q=0.0", False), ("gzip;q=x", False),
    ("br", False), ("", False), (None, False),
])
def test_accepts_gzip(value, ok):
    assert accepts_gzip(value) is ok


def test_etag_matches():
    assert etag_matches('W/"a"', 'W/"a"') and etag_matches('"x", "a"', 'W/"a"') and etag_matches("*", 'W/"a"')
    assert not etag_matches('W/"b"', 'W/"a"') and not etag_matches(None, 'W/"a"')


@pytest.mark.parametrize("path,text", [("/", ui.HTML), ("/app.css", ui.CSS), *ui.JS_FILES.items()])
def test_ui_files_are_compressed_and_sent_once(get, path, text):
    status, plain, head = get(path)
    assert (status, plain) == (200, text.encode()) and "Content-Encoding" not in head
    assert head["Cache-Control"] == "no-cache" and head["Vary"] == "Accept-Encoding"

    status, packed, zhead = get(path, Accept_Encoding="gzip, br")
    assert status == 200 and zhead["Content-Encoding"] == "gzip"
    assert gzip.decompress(packed) == plain and len(packed) < len(plain) / 2
    assert int(zhead["Content-Length"]) == len(packed)

    status, body, again = get(path, Accept_Encoding="gzip", If_None_Match=zhead["ETag"])
    assert (status, body) == (304, b"") and again["ETag"] == head["ETag"]
    assert "Content-Security-Policy" in again
    assert get(path, If_None_Match='W/"old"')[0] == 200


def test_big_json_is_compressed_but_never_stored(get):
    status, plain, head = get("/api/library", **AUTH)
    assert status == 200 and "Content-Encoding" not in head
    status, packed, zhead = get("/api/library", Accept_Encoding="gzip", **AUTH)
    assert zhead["Content-Encoding"] == "gzip" and zhead["Cache-Control"] == "no-store"
    assert len(packed) < len(plain) / 2
    assert len(json.loads(gzip.decompress(packed))["videos"]) == 20


def test_small_answers_and_fonts_stay_as_they_are(get):
    status, body, head = get("/api/queue", Accept_Encoding="gzip", **AUTH)
    assert status == 200 and json.loads(body)["jobs"] == [] and "Content-Encoding" not in head
    status, body, head = get("/fonts/SourceSans3.woff2", Accept_Encoding="gzip")
    assert status == 200 and body == ui.FONT_FILES["/fonts/SourceSans3.woff2"]
    assert "Content-Encoding" not in head and "max-age" in head["Cache-Control"]


def test_etag_does_not_open_the_api(get):
    assert get("/api/library", If_None_Match="*")[0] == 401
