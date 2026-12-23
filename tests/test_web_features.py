import http.client
import io
import json
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from uav_downloader.subtitles.engine import parse_whisper_progress_seconds
from uav_downloader.web import converter as conv_mod
from uav_downloader.web import notify as notify_mod
from uav_downloader.web.library import srt_to_vtt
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
def feat_web(tmp_path):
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


def test_whisper_progress_timestamp_parser():
    sample = "[00:00.000 --> 00:04.500] こんにちは\n[21:19.120 --> 21:22.800] テスト\n"
    assert parse_whisper_progress_seconds(sample) == 21 * 60 + 22
    sample_hr = "[01:02:03.000 --> 01:02:10.500] 長い動画\n"
    assert parse_whisper_progress_seconds(sample_hr) == 3600 + 2 * 60 + 10
    assert parse_whisper_progress_seconds("no timestamps here") is None


def test_srt_to_vtt_conversion():
    srt = "1\n00:00:01,250 --> 00:00:03,500\nสวัสดี\n"
    vtt = srt_to_vtt(srt)
    assert vtt.startswith("WEBVTT\n\n")
    assert "00:00:01.250 --> 00:00:03.500" in vtt
    assert "สวัสดี" in vtt


def test_stream_ticket_range_video_and_vtt_subtitle(feat_web):
    base, dl = feat_web
    auth = {"Authorization": "Bearer " + TOKEN}
    vid = dl / "CLIP-01.mp4"
    vid.write_bytes(b"0123456789abcdefghij")
    sub = dl / "CLIP-01.th.srt"
    sub.write_text("1\n00:00:00,000 --> 00:00:02,000\nทดสอบซับ\n", encoding="utf-8")

    status, _, raw = _req(base, "/api/library/stream-ticket", {"path": "CLIP-01.mp4"}, **auth)
    assert status == 200
    info = json.loads(raw)
    assert info["video_url"].startswith("/api/stream/")
    assert len(info["subtitles"]) == 1
    assert info["subtitles"][0]["lang"] == "th"

    # Range request (206 Partial Content)
    st2, hdrs2, chunk = _req(base, info["video_url"], Range="bytes=5-9")
    assert st2 == 206
    assert chunk == b"56789"
    assert hdrs2.get("Content-Range") == "bytes 5-9/20"

    # Subtitle WebVTT stream
    st3, hdrs3, vtt_raw = _req(base, info["subtitles"][0]["url"])
    assert st3 == 200
    assert "text/vtt" in hdrs3.get("Content-Type", "")
    assert vtt_raw.decode("utf-8").startswith("WEBVTT")


def test_webhook_config_validation_and_test_send(feat_web, monkeypatch):
    base, _dl = feat_web
    auth = {"Authorization": "Bearer " + TOKEN}
    sent_calls = []
    monkeypatch.setattr(notify_mod, "_post_json", lambda url, payload, timeout=10.0: sent_calls.append((url, payload)))

    # Reject non-HTTPS / localhost / private IPs / .local
    assert _req(base, "/api/notify/config", {"enabled": True, "discord_url": "http://evil.com/hook"}, **auth)[0] == 400
    assert _req(base, "/api/notify/config", {"enabled": True, "generic_url": "https://127.0.0.1/hook"}, **auth)[0] == 400
    assert _req(base, "/api/notify/config", {"enabled": True, "generic_url": "https://169.254.169.254/latest"}, **auth)[0] == 400
    assert _req(base, "/api/notify/config", {"enabled": True, "generic_url": "https://10.0.0.1/hook"}, **auth)[0] == 400
    assert _req(base, "/api/notify/config", {"enabled": True, "generic_url": "https://nas.local/hook"}, **auth)[0] == 400

    # Save valid Discord + Telegram config
    st, _, raw = _req(
        base,
        "/api/notify/config",
        {
            "enabled": True,
            "discord_url": "https://discord.com/api/webhooks/1/abc",
            "telegram_bot_token": "999:tok",
            "telegram_chat_id": "-100123",
        },
        **auth,
    )
    assert st == 200
    cfg = json.loads(raw)
    assert cfg["enabled"] is True
    assert cfg["telegram_configured"] is True
    assert "telegram_bot_token" not in cfg  # never leak secret token back

    # Test send
    st2, _, raw2 = _req(base, "/api/notify/test", {}, **auth)
    assert st2 == 200
    assert set(json.loads(raw2)["sent"]) == {"discord", "telegram"}
    assert len(sent_calls) == 2


def test_cancel_endpoint_and_auto_clean_after_export(feat_web, monkeypatch):
    base, dl = feat_web
    auth = {"Authorization": "Bearer " + TOKEN}

    # Cancel endpoint validates kind
    assert _req(base, "/api/library/cancel", {"kind": "invalid"}, **auth)[0] == 400
    for kind in ("convert", "subtitle", "enhance", "export", "pikpak"):
        assert _req(base, "/api/library/cancel", {"kind": kind}, **auth)[0] == 200

    # Auto-clean deletes local file after successful cloud export
    vid = dl / "CLEAN-01.mp4"
    vid.write_bytes(b"mp4-content")
    monkeypatch.setattr(conv_mod, "gdrive_available", lambda fresh=False: True)
    monkeypatch.setattr(conv_mod.shutil, "which", lambda name: f"/usr/bin/{name}")

    class FakeRclone:
        def __init__(self, cmd, **_kw):
            self.stderr = io.StringIO("100%\n")
            self.returncode = 0

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(conv_mod.subprocess, "Popen", FakeRclone)
    st, _, _ = _req(
        base,
        "/api/library/export",
        {"path": "CLEAN-01.mp4", "dest": "gdrive", "delete_after_export": True},
        **auth,
    )
    assert st == 202
    for _ in range(40):
        _, _, raw = _req(base, "/api/library", **auth)
        data = json.loads(raw)
        if data["export_task"]["status"] == "completed":
            break
        time.sleep(0.05)
    assert data["export_task"]["status"] == "completed"
    assert data["export_task"]["deleted_local"] is True
    assert not vid.exists()


def test_live_translation_progress_and_global_active_tasks(feat_web, monkeypatch):
    from uav_downloader.subtitles import engine as subtitle_engine

    base, dl = feat_web
    auth = {"Authorization": "Bearer " + TOKEN}
    vid = dl / "LIVE-01.mp4"
    vid.write_bytes(b"mp4")
    gate = threading.Event()

    def fake_generate(video_path, mode="th", progress_callback=None, cancel_check=None, asr_engine=None):
        if progress_callback:
            progress_callback("translate_th", 40)
        hook = getattr(subtitle_engine._translation_provider_state, "live_hook", None)
        assert callable(hook)
        hook({
            "cues_done": 40,
            "cues_total": 100,
            "eta": "1m 30s",
            "preview": [{"src": "ありがとう", "dst": "ขอบคุณนะ"}],
        })
        gate.wait(timeout=3.0)
        out = Path(video_path).with_suffix(".th.srt")
        out.write_text("1\n00:00:00,000 --> 00:00:01,000\nขอบคุณนะ\n", encoding="utf-8")
        return subtitle_engine.SubtitleResult((str(out),), (str(out),))

    monkeypatch.setattr(subtitle_engine, "generate_subtitles", fake_generate)

    # Thai jobs are only accepted with an LLM translator.
    assert _req(base, "/api/library/subtitle/translator",
                {"provider": "openai", "openai_api_key": "sk-test-live"}, **auth)[0] == 200
    st, _, _ = _req(base, "/api/library/subtitle/generate", {"path": "LIVE-01.mp4", "mode": "th"}, **auth)
    assert st == 202

    seen = None
    for _ in range(40):
        _, _, raw = _req(base, "/api/system", **auth)
        sys_data = json.loads(raw)
        if sys_data.get("active_tasks"):
            t = sys_data["active_tasks"][0]
            if t.get("preview"):
                seen = t
                break
        time.sleep(0.05)
    gate.set()

    assert seen is not None
    assert seen["kind"] == "subtitle"
    assert seen["percent"] == 40
    assert "40/100 lines" in seen["detail"]
    assert "ETA ~1m 30s" in seen["detail"]
    assert seen["preview"][0]["dst"] == "ขอบคุณนะ"


def test_history_log_records_and_clears(feat_web):
    base, _dl = feat_web
    auth = {"Authorization": "Bearer " + TOKEN}

    # Upload a file -> automatically logged in history
    parsed = urlsplit(base)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    try:
        payload = b"fake-mp4-video"
        conn.request(
            "POST",
            "/api/library/upload",
            body=payload,
            headers={
                "Host": parsed.netloc,
                "Authorization": "Bearer " + TOKEN,
                "Content-Type": "application/octet-stream",
                "Content-Length": str(len(payload)),
                "X-Filename": "HIST-01.mp4",
                "X-Folder": "ActressA",
                "X-Subtitle-Mode": "none",
            },
        )
        resp = conn.getresponse()
        assert resp.status == 201
        resp.read()
    finally:
        conn.close()

    st, _, raw = _req(base, "/api/history", **auth)
    assert st == 200
    hdata = json.loads(raw)
    assert hdata["total"] >= 1
    top = hdata["entries"][0]
    assert top["kind"] == "upload"
    assert top["status"] == "completed"
    assert top["name"] == "ActressA/HIST-01.mp4"
    assert top["size"] == len(payload)

    # Clear history
    st2, _, raw2 = _req(base, "/api/history/clear", {}, **auth)
    assert st2 == 200
    assert json.loads(raw2)["total"] == 0
    _, _, raw3 = _req(base, "/api/history", **auth)
    assert json.loads(raw3)["entries"] == []


def test_faster_whisper_runner_streams_progress_and_writes_srt(tmp_path, monkeypatch):
    import sys
    import types
    from uav_downloader.subtitles import engine as subtitle_engine

    called = {}

    class FakeSeg:
        def __init__(self, start, end, text):
            self.start = start
            self.end = end
            self.text = text

    class FakeInfo:
        duration = 120.0

    class FakeModel:
        def __init__(self, model_name, **kwargs):
            called["model"] = model_name
            called["kwargs"] = kwargs

        def transcribe(self, wav_path, **kwargs):
            called["transcribe"] = kwargs
            return iter([
                FakeSeg(0.0, 2.5, "こんにちは"),
                FakeSeg(2.6, 4.0, "ご視聴ありがとうございました"),
                FakeSeg(5.0, 6.0, "テスト"),
                FakeSeg(6.1, 7.0, "テスト"),
                FakeSeg(7.1, 8.0, "テスト"),  # 3rd consecutive repeat dropped
                FakeSeg(8.1, 9.0, "..."),    # punctuation-only dropped
            ]), FakeInfo()

    fake_mod = types.ModuleType("faster_whisper")
    fake_mod.WhisperModel = FakeModel
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_mod)

    progress_events = []
    out_base = str(tmp_path / "japanese")
    res = subtitle_engine._run_faster_whisper(
        "large-v3-turbo",
        str(tmp_path / "audio.wav"),
        out_base,
        str(tmp_path / "process.log"),
        None,
        progress_callback=lambda st, pct: progress_events.append((st, pct)),
    )
    assert res == out_base + ".srt"
    assert called["model"] == "large-v3-turbo"
    assert called["kwargs"]["compute_type"] == "int8"
    assert called["transcribe"]["vad_filter"] is True
    assert called["transcribe"]["condition_on_previous_text"] is False
    assert called["transcribe"]["beam_size"] == 5
    assert called["transcribe"]["repetition_penalty"] == 1.15
    content = Path(res).read_text(encoding="utf-8")
    assert "こんにちは" in content
    assert "ご視聴ありがとうございました" not in content
    assert content.count("テスト") == 2
    assert progress_events[-1] == ("transcribe_ja", 100)


def test_task_store_persists_and_auto_resumes_subtitle_on_restart(tmp_path, monkeypatch):
    from uav_downloader.subtitles import engine as subtitle_engine
    from uav_downloader.web.task_store import TaskStore

    dl = tmp_path / "downloads"
    st = tmp_path / "state"
    dl.mkdir()
    vid = dl / "RESUME-01.mp4"
    vid.write_bytes(b"mp4")

    store = TaskStore(st)
    store.set_jobs("subtitle", [{"path": "RESUME-01.mp4", "mode": "th"}])

    resumed = threading.Event()

    def fake_generate(video_path, mode="th", progress_callback=None, cancel_check=None, asr_engine=None):
        out = Path(video_path).with_suffix(".th.srt")
        out.write_text("1\n00:00:00,000 --> 00:00:01,000\nต่อจากเดิม\n", encoding="utf-8")
        resumed.set()
        return subtitle_engine.SubtitleResult((str(out),), (str(out),))

    monkeypatch.setattr(subtitle_engine, "generate_subtitles", fake_generate)

    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    try:
        assert resumed.wait(timeout=3.0)
        assert (dl / "RESUME-01.th.srt").is_file()
    finally:
        srv.server_close()
        q.close()



