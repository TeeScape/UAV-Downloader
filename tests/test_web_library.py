import http.client
import json
from pathlib import Path
import threading
import time
from urllib.parse import urlsplit

import pytest

from uav_downloader.subtitles import engine as subtitle_engine
from uav_downloader.web import library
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
def lib_web(tmp_path):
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


def test_library_scan_read_edit_move_download_delete(lib_web):
    base, dl = lib_web
    auth = {"Authorization": "Bearer " + TOKEN}

    # Unauthenticated rejected
    assert _req(base, "/api/library")[0] == 401

    # Seed a video with Thai subtitle + info.json inside an actress folder
    actress_dir = dl / "Yua Mikami"
    actress_dir.mkdir()
    video = actress_dir / "ABC-123.mp4"
    video.write_bytes(b"fake-video-bytes")
    sub = actress_dir / "ABC-123.th.srt"
    sub.write_text("1\n00:00:00,000 --> 00:00:02,000\nสวัสดี\n", encoding="utf-8")
    info = actress_dir / "ABC-123.info.json"
    info.write_text(
        json.dumps({"actresses": ["Yua Mikami"], "primary_actress": "Yua Mikami", "url": "https://jable.tv/videos/abc-123/"}),
        encoding="utf-8",
    )

    # Scan
    status, _, raw = _req(base, "/api/library", **auth)
    assert status == 200
    data = json.loads(raw)
    assert data["total_videos"] == 1
    assert data["folders"] == ["Yua Mikami"]
    item = data["videos"][0]
    assert item["path"] == "Yua Mikami/ABC-123.mp4"
    assert item["actresses"] == ["Yua Mikami"]
    assert len(item["subtitles"]) == 1
    assert item["subtitles"][0]["lang"] == "th"

    # Path traversal blocked
    assert _req(base, "/api/library/subtitle/read", {"path": "../secret.srt"}, **auth)[0] == 400
    assert _req(base, "/api/library/delete", {"path": "/etc/passwd"}, **auth)[0] == 400

    # Read & edit Thai subtitle
    status, _, raw = _req(base, "/api/library/subtitle/read", {"path": "Yua Mikami/ABC-123.th.srt"}, **auth)
    assert status == 200
    assert "สวัสดี" in json.loads(raw)["content"]

    updated_srt = "1\n00:00:00,000 --> 00:00:02,000\nสวัสดีครับ\n"
    status, _, _ = _req(
        base,
        "/api/library/subtitle/save",
        {"path": "Yua Mikami/ABC-123.th.srt", "content": updated_srt},
        **auth,
    )
    assert status == 200
    assert sub.read_text(encoding="utf-8") == updated_srt

    # Download subtitle
    status, headers, raw = _req(base, "/api/library/download", {"path": "Yua Mikami/ABC-123.th.srt"}, **auth)
    assert status == 200
    assert raw.decode("utf-8") == updated_srt

    # Move & rename bundle (video + .th.srt + .info.json move together; old folder cleaned)
    status, _, raw = _req(
        base,
        "/api/library/move",
        {"path": "Yua Mikami/ABC-123.mp4", "folder": "Remu Suzumori", "name": "XYZ-999"},
        **auth,
    )
    assert status == 200
    moved_data = json.loads(raw)
    assert moved_data["videos"][0]["path"] == "Remu Suzumori/XYZ-999.mp4"
    assert (dl / "Remu Suzumori" / "XYZ-999.th.srt").is_file()
    assert (dl / "Remu Suzumori" / "XYZ-999.info.json").is_file()
    assert not actress_dir.exists()

    # Delete subtitle only
    status, _, raw = _req(
        base,
        "/api/library/delete",
        {"path": "Remu Suzumori/XYZ-999.th.srt", "include_sidecars": False},
        **auth,
    )
    assert status == 200
    assert json.loads(raw)["videos"][0]["subtitles"] == []
    assert (dl / "Remu Suzumori" / "XYZ-999.mp4").is_file()

    # Delete video + remaining sidecars
    status, _, raw = _req(
        base,
        "/api/library/delete",
        {"path": "Remu Suzumori/XYZ-999.mp4", "include_sidecars": True},
        **auth,
    )
    assert status == 200
    assert json.loads(raw)["total_videos"] == 0
    assert not (dl / "Remu Suzumori").exists()


def test_library_generate_subtitle_endpoint(lib_web, monkeypatch):
    base, dl = lib_web
    (dl / "Yua Mikami").mkdir(parents=True, exist_ok=True)
    (dl / "Yua Mikami" / "SSIS-001.mp4").write_bytes(b"mp4")
    auth = {"Authorization": "Bearer " + TOKEN}
    video = dl / "clip.mp4"
    video.write_bytes(b"video")

    def fake_generate(video_path, mode="none", progress_callback=None, **_kw):
        out = dl / "clip.th.srt"
        out.write_text("1\n00:00:00,000 --> 00:00:01,000\nทดสอบ\n", encoding="utf-8")
        if progress_callback:
            progress_callback("done", 100)
        return subtitle_engine.SubtitleResult((str(out),), (str(out),))

    monkeypatch.setattr(subtitle_engine, "generate_subtitles", fake_generate)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("UAV_TRANSLATION_API_KEY", raising=False)

    # Without an LLM translator the request is refused before it is queued.
    status, _, raw = _req(base, "/api/library/subtitle/generate", {"path": "clip.mp4", "mode": "th"}, **auth)
    assert status == 400 and "cannot write Thai" in json.loads(raw)["error"]
    assert _req(base, "/api/library/subtitle/translator",
                {"provider": "openai", "openai_api_key": "sk-test-preflight"}, **auth)[0] == 200

    status, _, raw = _req(
        base,
        "/api/library/subtitle/generate",
        {"path": "clip.mp4", "mode": "th"},
        **auth,
    )
    assert status == 202
    assert json.loads(raw)["subtitle_task"]["mode"] == "th"

    for _ in range(30):
        status, _, raw = _req(base, "/api/library", **auth)
        data = json.loads(raw)
        if data["subtitle_task"]["status"] == "completed":
            break
        time.sleep(0.05)

    assert data["subtitle_task"]["status"] == "completed"
    assert data["videos"][0]["subtitles"][0]["lang"] == "th"


def test_library_upload_video_and_trigger_subtitle(lib_web, monkeypatch):
    base, dl = lib_web
    parsed = urlsplit(base)

    def fake_generate(video_path, mode="none", progress_callback=None, **_kw):
        out = dl / "Yua Mikami" / "local-clip.th.srt"
        out.write_text("1\n00:00:00,000 --> 00:00:01,000\nอัปโหลดสำเร็จ\n", encoding="utf-8")
        if progress_callback:
            progress_callback("done", 100)
        return subtitle_engine.SubtitleResult((str(out),), (str(out),))

    monkeypatch.setattr(subtitle_engine, "generate_subtitles", fake_generate)

    payload = b"fake-mp4-binary-stream"
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    try:
        conn.request(
            "POST",
            "/api/library/upload",
            body=payload,
            headers={
                "Host": parsed.netloc,
                "Authorization": "Bearer " + TOKEN,
                "Content-Type": "application/octet-stream",
                "Content-Length": str(len(payload)),
                "X-Filename": "local-clip.mp4",
                "X-Folder": "Yua Mikami",
                "X-Subtitle-Mode": "th",
            },
        )
        resp = conn.getresponse()
        body = json.loads(resp.read())
        assert resp.status == 201
        assert body["uploaded"] == "Yua Mikami/local-clip.mp4"
        assert (dl / "Yua Mikami" / "local-clip.mp4").read_bytes() == payload
    finally:
        conn.close()

    # Reject unsupported extension
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    try:
        conn.request(
            "POST",
            "/api/library/upload",
            body=b"abc",
            headers={
                "Host": parsed.netloc,
                "Authorization": "Bearer " + TOKEN,
                "Content-Type": "application/octet-stream",
                "Content-Length": "3",
                "X-Filename": "malware.exe",
            },
        )
        assert conn.getresponse().status == 400
    finally:
        conn.close()


def test_groq_settings_endpoint_and_asr_engine_routing(lib_web, monkeypatch):
    base, dl = lib_web
    (dl / "Yua Mikami").mkdir(parents=True, exist_ok=True)
    (dl / "Yua Mikami" / "SSIS-001.mp4").write_bytes(b"mp4")
    auth = {"Authorization": "Bearer " + TOKEN}
    subtitle_engine.configure_groq(api_key="", model="whisper-large-v3-turbo")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("UAV_GROQ_API_KEY", raising=False)

    status, _, raw = _req(base, "/api/library/subtitle/groq", {
        "api_key": "gsk_test_1234567890abcd",
        "model": "whisper-large-v3",
    }, **auth)
    res = json.loads(raw)
    assert status == 200
    caps = res["subtitle_capabilities"]
    assert caps["groq_configured"] is True
    assert caps["groq_masked_key"] == "gsk_...abcd"
    assert "gsk_test_1234567890abcd" not in json.dumps(res)
    assert caps["groq_model"] == "whisper-large-v3"

    seen = {}

    def fake_generate(video_path, mode="none", progress_callback=None, **_kw):
        seen["active_engine"] = subtitle_engine.active_whisper_engine()
        out = dl / "Yua Mikami" / "SSIS-001.th.srt"
        out.write_text("1\n00:00:00,000 --> 00:00:01,000\nสวัสดี\n", encoding="utf-8")
        if progress_callback:
            progress_callback("done", 100)
        return subtitle_engine.SubtitleResult((str(out),), (str(out),))

    monkeypatch.setattr(subtitle_engine, "generate_subtitles", fake_generate)

    status, _, _ = _req(base, "/api/library/subtitle/generate", {
        "path": "Yua Mikami/SSIS-001.mp4",
        "mode": "th",
        "asr_engine": "groq",
        "translator": "groq",
    }, **auth)
    assert status == 202
    deadline = time.time() + 5
    while time.time() < deadline:
        _, _, raw_lib = _req(base, "/api/library", **auth)
        lib = json.loads(raw_lib)
        if lib["subtitle_task"]["status"] == "completed":
            break
        time.sleep(0.05)
    assert seen["active_engine"] == "groq"

    status, _, raw_clr = _req(base, "/api/library/subtitle/groq", {"api_key": ""}, **auth)
    cleared = json.loads(raw_clr)
    assert status == 200
    assert cleared["subtitle_capabilities"]["groq_configured"] is False
    subtitle_engine.configure_groq(api_key="", model="whisper-large-v3-turbo")


def test_run_groq_whisper_chunks_and_offsets_srt(tmp_path, monkeypatch):
    from pathlib import Path
    wav_path = tmp_path / "audio.wav"
    wav_path.write_bytes(b"RIFF0000WAVE")
    out_base = tmp_path / "japanese"
    log_path = tmp_path / "process.log"

    monkeypatch.setenv("GROQ_API_KEY", "gsk_unit_test_key_9999")
    monkeypatch.setattr(subtitle_engine, "locate_ffmpeg", lambda: "/usr/bin/ffmpeg")
    monkeypatch.setattr(subtitle_engine, "_wav_duration_seconds", lambda _p: 1200.0)

    def fake_run_process(argv, *_a, **_kw):
        from pathlib import Path
        chunk_dir = Path(argv[-1]).parent
        chunk_dir.mkdir(parents=True, exist_ok=True)
        for idx in range(2):
            (chunk_dir / f"chunk_{idx:04d}.mp3").write_bytes(b"ID3-fake-mp3")

    monkeypatch.setattr(subtitle_engine, "_run_process", fake_run_process)

    responses = [
        {
            "segments": [
                {"start": 1.0, "end": 3.0, "text": "こんにちは", "no_speech_prob": 0.1, "avg_logprob": -0.2},
                {"start": 4.0, "end": 5.0, "text": "ご視聴ありがとうございました", "no_speech_prob": 0.1, "avg_logprob": -0.2},
            ]
        },
        {
            "segments": [
                {"start": 2.5, "end": 5.0, "text": "お元気ですか", "no_speech_prob": 0.1, "avg_logprob": -0.2},
                {"start": 6.0, "end": 7.0, "text": "無音", "no_speech_prob": 0.9, "avg_logprob": -1.5},
            ]
        },
    ]

    def fake_chunk_call(_key, model, chunk_path, _cancel):
        assert model == "whisper-large-v3-turbo"
        return responses[0] if chunk_path.endswith("0000.mp3") else responses[1]

    monkeypatch.setattr(subtitle_engine, "_groq_transcribe_chunk", fake_chunk_call)
    srt_file = subtitle_engine._run_groq_whisper(
        "whisper-large-v3-turbo", str(wav_path), str(out_base), str(log_path), None,
    )
    assert srt_file is not None
    content = Path(srt_file).read_text(encoding="utf-8")
    assert "00:00:01,000 --> 00:00:03,000\nこんにちは" in content
    assert "00:15:02,500 --> 00:15:05,000\nお元気ですか" in content
    assert "ご視聴ありがとうございました" not in content
    assert "無音" not in content


def test_translator_settings_openai_and_groq_routing(lib_web, monkeypatch):
    from uav_downloader.subtitles import llm as subtitle_llm

    base, dl = lib_web
    (dl / "Yua Mikami").mkdir(parents=True, exist_ok=True)
    (dl / "Yua Mikami" / "SSIS-001.mp4").write_bytes(b"mp4")
    auth = {"Authorization": "Bearer " + TOKEN}
    subtitle_engine.configure_groq(api_key="gsk_tx_test_9999", model="whisper-large-v3-turbo")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("UAV_TRANSLATION_API_KEY", raising=False)

    # Verify Groq LLM endpoint & payload formatting
    groq_settings = subtitle_llm.LlmTranslationSettings(
        enabled=True, provider="groq", model="llama-3.3-70b-versatile",
    )
    assert subtitle_llm._provider_endpoint(groq_settings) == "https://api.groq.com/openai/v1/chat/completions"

    # Save OpenAI GPT-4o-mini translation settings
    status, _, raw = _req(base, "/api/library/subtitle/translator", {
        "provider": "openai",
        "openai_api_key": "sk-proj-test-secret-4321",
        "openai_model": "gpt-4o-mini",
        "groq_model": "llama-3.3-70b-versatile",
    }, **auth)
    res = json.loads(raw)
    assert status == 200
    caps = res["subtitle_capabilities"]
    assert caps["translator_provider"] == "openai"
    assert caps["openai_configured"] is True
    assert caps["openai_masked_key"] == "sk-p...4321"
    assert "sk-proj-test-secret-4321" not in raw.decode("utf-8")
    assert caps["openai_model"] == "gpt-4o-mini"

    seen = []

    def fake_generate(video_path, mode="none", progress_callback=None, **_kw):
        prof = subtitle_engine._selected_translation_profile()
        seen.append((prof.provider, prof.model, prof.base_url))
        out = dl / "Yua Mikami" / "SSIS-001.th.srt"
        out.write_text("1\n00:00:00,000 --> 00:00:01,000\nสวัสดี\n", encoding="utf-8")
        if progress_callback:
            progress_callback("done", 100)
        return subtitle_engine.SubtitleResult((str(out),), (str(out),))

    monkeypatch.setattr(subtitle_engine, "generate_subtitles", fake_generate)

    # Default 'auto' uses saved OpenAI gpt-4o-mini
    st, _, _ = _req(base, "/api/library/subtitle/generate", {
        "path": "Yua Mikami/SSIS-001.mp4",
        "mode": "th",
        "translator": "auto",
    }, **auth)
    assert st == 202
    deadline = time.time() + 5
    while time.time() < deadline:
        _, _, lib_raw = _req(base, "/api/library", **auth)
        if json.loads(lib_raw)["subtitle_task"]["status"] == "completed":
            break
        time.sleep(0.05)

    # Explicit 'groq' override uses Groq LLM + Groq key
    st2, _, _ = _req(base, "/api/library/subtitle/generate", {
        "path": "Yua Mikami/SSIS-001.mp4",
        "mode": "th",
        "translator": "groq",
    }, **auth)
    assert st2 == 202
    deadline = time.time() + 5
    while time.time() < deadline:
        _, _, lib_raw = _req(base, "/api/library", **auth)
        if json.loads(lib_raw)["subtitle_task"]["status"] == "completed" and len(seen) >= 2:
            break
        time.sleep(0.05)

    assert seen[0] == ("openai", "gpt-4o-mini", "https://api.openai.com/v1")
    assert seen[1] == ("groq", "llama-3.3-70b-versatile", "https://api.groq.com/openai/v1")

    subtitle_engine.configure_groq(api_key="", model="whisper-large-v3-turbo")


def test_subtitle_transform_shift_and_replace(lib_web):
    base, dl = lib_web
    auth = {"Authorization": "Bearer " + TOKEN}
    sub_dir = dl / "Actress"
    sub_dir.mkdir(parents=True, exist_ok=True)
    sub_file = sub_dir / "TEST-01.th.srt"
    sub_file.write_text(
        "1\n00:00:01,000 --> 00:00:03,000\nสวัสดี ยูอา\n\n"
        "2\n00:00:05,500 --> 00:00:07,000\nขอบคุณ ยูอา 1\n",
        encoding="utf-8",
    )

    # Shift +500ms
    st, _, raw = _req(base, "/api/library/subtitle/transform", {
        "path": "Actress/TEST-01.th.srt",
        "action": "shift",
        "offset_ms": 500,
    }, **auth)
    assert st == 200
    res = json.loads(raw)
    assert res["cues_shifted"] == 2
    assert "00:00:01,500 --> 00:00:03,500" in res["content"]
    assert "00:00:06,000 --> 00:00:07,500" in res["content"]

    # Negative shift clamps to 00:00:00,000 instead of negative
    st, _, raw = _req(base, "/api/library/subtitle/transform", {
        "path": "Actress/TEST-01.th.srt",
        "action": "shift",
        "offset_ms": -2000,
    }, **auth)
    assert st == 200
    res = json.loads(raw)
    assert "00:00:00,000 --> 00:00:01,500" in res["content"]

    # Find & Replace only touches dialogue lines, never cue indices or timestamps
    st, _, raw = _req(base, "/api/library/subtitle/transform", {
        "path": "Actress/TEST-01.th.srt",
        "action": "replace",
        "find": "1",
        "replace": "หนึ่ง",
    }, **auth)
    assert st == 200
    res = json.loads(raw)
    assert res["replacements"] == 1
    assert res["cues_changed"] == 1
    assert "ขอบคุณ ยูอา หนึ่ง" in res["content"]
    assert res["content"].startswith("1\n00:00:00,000")


def test_scan_library_populates_status_badges(tmp_path):
    from uav_downloader.web.library import scan_library

    dl = tmp_path / "dl"
    (dl / "Actress").mkdir(parents=True)
    (dl / "Actress" / "ABC-01.demosaic.softsub.mp4").write_bytes(b"mp4")
    (dl / "Actress" / "ABC-01.demosaic.softsub.th.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")

    res = scan_library(dl)
    assert res["total_videos"] == 1
    vid = res["videos"][0]
    assert vid["has_th_sub"] is True
    assert vid["is_enhanced"] is True
    assert set(vid["badges"]) >= {"TH Sub", "De-mosaic", "Softsub"}


def test_converted_copies_are_marked_and_leave_sidecars(tmp_path):
    from uav_downloader.web.library import delete_library_item, scan_library
    folder = tmp_path / 'A'
    folder.mkdir()
    for name in ('x-1.mp4', 'x-1.webm', 'x-1 (2).mp4', 'x-1_720p.mp4', 'x-12.mp4'):
        (folder / name).write_bytes(b'v')
    (folder / 'x-1.th.srt').write_text('s')
    (folder / 'x-1.info.json').write_text('{"url": "https://example.test/x-1"}')
    import os
    os.utime(folder / 'x-1.mp4', (1000, 1000))        # the download came first
    found = {v['name']: v.get('variant_of') for v in scan_library(tmp_path)['videos']}
    assert found['x-12.mp4'] is None
    assert found['x-1 (2).mp4'] == found['x-1_720p.mp4']
    assert found['x-1.webm'] == found['x-1 (2).mp4'] == 'A/x-1.mp4'
    assert found['x-1.mp4'] is None
    delete_library_item(tmp_path, 'A/x-1.webm', include_sidecars=True)
    assert (folder / 'x-1.th.srt').exists() and (folder / 'x-1.info.json').exists()
    delete_library_item(tmp_path, 'A/x-1.mp4', include_sidecars=True)
    assert not (folder / 'x-1.th.srt').exists()


def test_download_ticket_streams_file_as_attachment(lib_web):
    base, dl = lib_web
    auth = {"Authorization": "Bearer " + TOKEN}
    folder = dl / "Yua Mikami"
    folder.mkdir()
    payload = b"\x00video-bytes" * 5000
    (folder / "ABC-123.mp4").write_bytes(payload)

    # Asking for a ticket needs auth; collecting the file does not (the ticket is the capability).
    assert _req(base, "/api/library/download-ticket", {"path": "Yua Mikami/ABC-123.mp4"})[0] == 401
    status, _, raw = _req(base, "/api/library/download-ticket", {"path": "Yua Mikami/ABC-123.mp4"}, **auth)
    assert status == 200
    info = json.loads(raw)
    assert info["name"] == "ABC-123.mp4" and info["url"].startswith("/api/dl/")
    status, headers, body = _req(base, info["url"])
    assert status == 200 and body == payload
    assert headers["Content-Disposition"].startswith("attachment; filename*=UTF-8''ABC-123.mp4")
    assert headers["Content-Length"] == str(len(payload))

    # Unknown tickets, paths outside the library and unsupported types are refused.
    assert _req(base, "/api/dl/not-a-ticket")[0] == 404
    assert _req(base, "/api/library/download-ticket", {"path": "../etc/passwd"}, **auth)[0] == 400
    (folder / "notes.txt").write_text("x")
    assert _req(base, "/api/library/download-ticket", {"path": "Yua Mikami/notes.txt"}, **auth)[0] == 400


def test_files_download_ticket(lib_web):
    base, dl = lib_web
    auth = {"Authorization": "Bearer " + TOKEN}
    (dl / "notes.txt").write_text("hello")
    status, _, raw = _req(base, "/api/files/download-ticket", {"path": "notes.txt"}, **auth)
    assert status == 200
    assert _req(base, json.loads(raw)["url"])[2] == b"hello"
    assert _req(base, "/api/files/download-ticket", {"path": "missing.txt"}, **auth)[0] == 404
