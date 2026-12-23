import http.client
import json
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from uav_downloader.subtitles import engine as subtitle_engine
from uav_downloader.web import pikpak as pikpak_mod
from uav_downloader.web.library import LibrarySubtitleRunner
from uav_downloader.web.queue import QueueManager
from uav_downloader.web.server import make_server

TOKEN = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"


def _req(base, path, body=None, **headers):
    parsed = urlsplit(base)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    try:
        hdrs = {"Host": parsed.netloc, **headers}
        if body is None:
            conn.request("GET", path, headers=hdrs)
        else:
            raw = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
            hdrs["Content-Length"] = str(len(raw))
            conn.request("POST", path, body=raw, headers=hdrs)
        resp = conn.getresponse()
        return resp.status, dict(resp.getheaders()), resp.read()
    finally:
        conn.close()


@pytest.fixture
def pp_web(tmp_path):
    dl = tmp_path / "downloads"
    st = tmp_path / "state"
    dl.mkdir()
    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", dl
    finally:
        srv.shutdown()
        srv.server_close()
        q.close()


def test_pikpak_ls_and_pull_triggers_thai_subtitle(pp_web, monkeypatch):
    base, dl = pp_web
    auth = {"Authorization": "Bearer " + TOKEN}

    monkeypatch.setattr(pikpak_mod, "available", lambda: True)

    def fake_run_cli(*args, **_kw):
        if args[0] == "ls":
            return json.dumps({
                "files": [
                    {"id": "fld_1", "name": "JAV", "kind": "drive#folder", "size": "0"},
                    {"id": "vid_123", "name": "ABC-123.mp4", "kind": "drive#file", "size": "1024", "mime_type": "video/mp4"},
                ],
                "next_page_token": "",
            })
        if args[0] == "get":
            return json.dumps({
                "id": "vid_123",
                "name": "ABC-123.mp4",
                "kind": "drive#file",
                "size": "1024",
                "mime_type": "video/mp4",
            })
        raise AssertionError(f"Unexpected CLI args: {args}")

    class FakePopen:
        def __init__(self, cmd, **_kw):
            out_path = Path(cmd[cmd.index("-o") + 1])
            out_path.write_bytes(b"fake-pikpak-video")
            self.returncode = 0
            self.stderr = None

        def poll(self):
            return 0

    def fake_generate(video_path, mode="none", progress_callback=None, **_kw):
        out = Path(video_path).with_suffix(".th.srt")
        out.write_text("1\n00:00:00,000 --> 00:00:01,000\nซับจาก PikPak\n", encoding="utf-8")
        if progress_callback:
            progress_callback("done", 100)
        return subtitle_engine.SubtitleResult((str(out),), (str(out),))

    monkeypatch.setattr(pikpak_mod, "run_cli", fake_run_cli)
    monkeypatch.setattr(pikpak_mod.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(subtitle_engine, "generate_subtitles", fake_generate)
    # A translator is configured: this test is about the pull pipeline.
    monkeypatch.setattr(LibrarySubtitleRunner, "require_llm_translator", lambda *a, **k: None)

    # Status
    status, _, raw = _req(base, "/api/pikpak/status", **auth)
    assert status == 200
    assert json.loads(raw)["available"] is True

    # List folder
    status, _, raw = _req(base, "/api/pikpak/ls", {"folder": ""}, **auth)
    assert status == 200
    items = json.loads(raw)["items"]
    assert items[0]["kind"] == "folder"
    assert items[1]["id"] == "vid_123"

    # Bad ID rejected
    assert _req(base, "/api/pikpak/ls", {"folder": "../bad"}, **auth)[0] == 400

    # Pull video + Thai subtitle
    status, _, raw = _req(
        base,
        "/api/pikpak/pull",
        {"id": "vid_123", "folder": "Yua Mikami", "subtitle_mode": "th"},
        **auth,
    )
    assert status == 202

    # Wait for pull + subtitle completion
    for _ in range(40):
        _, _, sraw = _req(base, "/api/pikpak/status", **auth)
        if json.loads(sraw)["task"]["status"] == "completed":
            break
        time.sleep(0.05)

    assert (dl / "Yua Mikami" / "ABC-123.mp4").is_file()

    for _ in range(40):
        _, _, lraw = _req(base, "/api/library", **auth)
        ldata = json.loads(lraw)
        if ldata["subtitle_task"]["status"] == "completed":
            break
        time.sleep(0.05)

    assert (dl / "Yua Mikami" / "ABC-123.th.srt").is_file()
