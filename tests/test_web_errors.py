import http.client
import io
import json
import logging
import threading
from urllib.parse import urlsplit

import pytest

from uav_downloader.core.storage import StorageWriteError
from uav_downloader.web import errors, routes_core, routes_get
from uav_downloader.web.queue import QueueManager
from uav_downloader.web.server import make_server

TOKEN = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"
# Fake secrets are assembled at runtime so scanners do not mistake fixtures for real keys.
FAKE_PW = "hun" + "ter2"
FAKE_OPENAI = "sk-" + "proj-" + "ABCDEFGHIJKLMNOPQRSTUVWX"
FAKE_SK = "sk-" + "ABCDEFGHIJKLMNOPQRSTUVWX"


@pytest.mark.parametrize("raw, secret", [
    ("Authorization: Bearer abcdefghijklmnop123", "abcdefghijklmnop123"),
    ("proxy https://bob:" + FAKE_PW + "@proxy.example.com:8080/x", FAKE_PW),
    ("GET https://api.groq.com/v1?api_key=gsk_ABCDEFGHIJKLMNOPQRSTUV&x=1", "gsk_ABCDEFGHIJKLMNOPQRSTUV"),
    ('{"message": "Incorrect API key provided: ' + FAKE_OPENAI + '"}', "ABCDEFGHIJKLMNOPQRSTUVWX"),
    ("https://discord.com/api/webhooks/123456/abcDEF-ghiJKL", "abcDEF-ghiJKL"),
    ("https://api.telegram.org/bot123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsawabc/sendMessage",
     "AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsawabc"),
    ("password: " + FAKE_PW + " token=abc123", FAKE_PW),
    ("password: " + FAKE_PW + " token=abc123", "abc123"),
])
def test_redact_masks_secrets(raw, secret):
    out = errors.redact(raw)
    assert secret not in out
    assert errors.REDACTED in out


def test_redact_shortens_absolute_paths_but_keeps_urls_and_api_routes():
    out = errors.redact("No such file: '/home/deploy/uav-downloader/download/Actress/clip.mp4'")
    assert out == "No such file: '…/clip.mp4'"
    assert errors.redact("C:\\Users\\me\\Videos\\x.mp4 missing") == "…/x.mp4 missing"
    keep = "see https://example.com/a/b/c.mp4 and /api/queue, ratio 3/4"
    assert errors.redact(keep) == keep
    # Logs keep paths (operators need them) but still drop secrets.
    log_text = errors.redact("/srv/x/y.mp4 Bearer abcdefghijklmnop", paths=False)
    assert "/srv/x/y.mp4" in log_text and "abcdefghijklmnop" not in log_text


def test_redact_survives_an_exception_whose_str_raises():
    class Weird(Exception):
        def __str__(self):
            raise RuntimeError("no")
    assert errors.redact(Weird()) == "<unprintable Weird>"
    assert errors.public_error(Weird(), "x") == "<unprintable Weird>"


def test_public_error_first_line_limit_and_fallback():
    assert errors.public_error(RuntimeError(""), "Convert failed") == "Convert failed"
    assert errors.public_error(RuntimeError("ffmpeg died\nTraceback..."), "x") == "ffmpeg died"
    long = errors.public_error(RuntimeError("a" * 1000), "x", limit=50)
    assert len(long) == 50 and long.endswith("…")


@pytest.mark.parametrize("exc, status, message, logged", [
    (FileNotFoundError("x"), 404, "File not found", False),
    (KeyError("x"), 404, "Job not found", False),
    (StorageWriteError("/x/y", OSError("disk")), 503,
     "Storage failed; queue halted. Check disk health before resuming.", True),
    (ValueError("Bad URL"), 400, "Bad URL", False),
    (ValueError(""), 400, "Invalid request or unsupported URL/settings", False),
    (ValueError("x" * 300), 400, "Invalid request or unsupported URL/settings", False),
    (PermissionError("denied"), 503, "I/O unavailable", True),
    (RuntimeError("boom"), 500, "Internal error", True),
])
def test_map_exception(exc, status, message, logged):
    assert errors.map_exception(exc) == (status, message, logged)


def test_formatter_masks_secrets_inside_tracebacks():
    stream = io.StringIO()
    logger = logging.getLogger("uav_downloader.test_errors_fmt")
    handler = logging.StreamHandler(stream)
    handler.setFormatter(errors.RedactingFormatter("%(message)s"))
    logger.addHandler(handler)
    logger.propagate = False
    try:
        try:
            raise RuntimeError("call failed: Authorization: Bearer " + FAKE_SK + " at /srv/a/b.mp4")
        except RuntimeError as exc:
            ref = errors.log_failure(logger, "Thing failed", exc)
    finally:
        logger.removeHandler(handler)
    text = stream.getvalue()
    assert f"[ref {ref}]" in text
    assert "Traceback" in text and "/srv/a/b.mp4" in text
    assert "ABCDEFGHIJKLMNOPQRSTUVWX" not in text


def test_setup_logging_is_idempotent():
    logger = logging.getLogger(errors.LOGGER_NAME)
    saved = (logger.handlers[:], logger.level, logger.propagate)
    try:
        errors.setup_logging("DEBUG", stream=io.StringIO())
        count = len(logger.handlers)
        errors.setup_logging("INFO")
        assert len(logger.handlers) == count
        assert sum(getattr(h, "_uav_redacting", False) for h in logger.handlers) == 1
        assert logger.level == logging.INFO
        errors.setup_logging("no-such-level")
        assert logger.level == logging.INFO
    finally:
        logger.handlers[:], logger.level, logger.propagate = saved


def _request(base, method, path, body=None):
    parsed = urlsplit(base)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    headers = {"Host": parsed.netloc, "Authorization": "Bearer " + TOKEN}
    payload = None
    if body is not None:
        payload = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
        headers["Content-Length"] = str(len(payload))
    try:
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read() or b"{}")
    finally:
        conn.close()


@pytest.fixture
def server(tmp_path):
    dl, st = tmp_path / "downloads", tmp_path / "state"
    dl.mkdir()
    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}"
    finally:
        srv.shutdown()
        srv.server_close()
        q.close()


def test_unexpected_get_error_is_500_with_ref_and_logged(server, monkeypatch, caplog):
    def boom(_ctx):
        raise RuntimeError("upstream said: api_key=gsk_ABCDEFGHIJKLMNOPQRSTUV")
    monkeypatch.setitem(routes_get.GET_ROUTES, "/api/history", boom)
    monkeypatch.setattr(logging.getLogger("uav_downloader"), "propagate", True)
    with caplog.at_level(logging.ERROR, logger="uav_downloader"):
        status, data = _request(server, "GET", "/api/history")
    assert status == 500
    assert data["error"].startswith("Internal error (ref ")
    ref = data["error"][len("Internal error (ref "):-1]
    assert "gsk_" not in data["error"]
    assert any(ref in rec.getMessage() for rec in caplog.records)


def test_post_value_error_message_hides_server_paths(server, monkeypatch):
    def bad(_req, _data, _ctx):
        raise ValueError("Cannot read /home/deploy/uav-downloader/download/A/clip.mp4")
    monkeypatch.setitem(routes_core.POST_ROUTES, "/api/test-errors", bad)
    status, data = _request(server, "POST", "/api/test-errors", {"x": 1})
    assert status == 400
    assert data == {"error": "Cannot read …/clip.mp4"}


def test_post_unexpected_error_returns_json_500(server, monkeypatch):
    def crash(_req, _data, _ctx):
        raise AttributeError("'NoneType' object has no attribute 'x'")
    monkeypatch.setitem(routes_core.POST_ROUTES, "/api/test-errors", crash)
    status, data = _request(server, "POST", "/api/test-errors", {"x": 1})
    assert status == 500 and data["error"].startswith("Internal error (ref ")


def test_download_failure_hides_reason_from_client_but_logs_it_with_ref(tmp_path, monkeypatch, caplog):
    import time

    def runner(*_args):
        raise RuntimeError("403 from https://cdn.example.com/v.m3u8?token=SECRETSECRET")

    q = QueueManager(tmp_path / "dl", tmp_path / "st", runner=runner, retry_delays=())
    pkg = logging.getLogger("uav_downloader")
    monkeypatch.setattr(pkg, "propagate", True)
    try:
        with caplog.at_level(logging.WARNING, logger="uav_downloader"):
            q.add([{"url": "https://jable.tv/videos/test-123/"}])
            until = time.monotonic() + 4
            while time.monotonic() < until and q.snapshot()["jobs"][0]["status"] != "failed":
                time.sleep(0.01)
        job = q.snapshot()["jobs"][0]
    finally:
        q.close()
    assert job["status"] == "failed"
    detail = job["logs"][-1]
    assert "RuntimeError" in detail and "(ref " in detail and "cdn.example.com" not in detail
    ref = detail.rsplit("(ref ", 1)[1].rstrip(")")
    logged = [r.getMessage() for r in caplog.records if ref in r.getMessage()]
    assert logged and "cdn.example.com" in logged[0]
    assert "SECRETSECRET" not in logged[0]
