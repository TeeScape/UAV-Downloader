import http.client
import io
import json
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from uav_downloader.web import enhance as enhance_mod
from uav_downloader.web.queue import QueueManager
from uav_downloader.web.server import make_server


def _patch_run(monkeypatch, fake_run):
    """Fake one-shot ffmpeg steps, which run through a cancellable Popen."""
    monkeypatch.setattr(enhance_mod.subprocess, "run", fake_run)
    tool_popen = enhance_mod.subprocess.Popen

    class _OneShot:
        def __init__(self, cmd, **kw):
            res = fake_run(cmd, **kw)
            self.returncode = res.returncode
            self._err = getattr(res, "stderr", "") or ""
            self.stdout = None

        def communicate(self):
            return "", self._err

        def terminate(self):
            pass

        def wait(self):
            return self.returncode

    def popen(cmd, **kw):
        if "--output" in cmd or "-m" in cmd:  # lada / convertor tool stages
            return tool_popen(cmd, **kw)
        return _OneShot(cmd, **kw)

    monkeypatch.setattr(enhance_mod.subprocess, "Popen", popen)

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


def test_build_lada_argv_hq_and_fast(tmp_path):
    wdir = tmp_path / "weights"
    wdir.mkdir()
    (wdir / "lada_mosaic_detection_model_v4_accurate.pt").write_bytes(b"det")
    full = wdir / "lada_mosaic_restoration_model_generic_v1.2_full.pth"
    full.write_bytes(b"full")

    hq_cmd = enhance_mod.build_lada_argv(
        "/usr/local/bin/lada-run",
        tmp_path / "in.mp4",
        tmp_path / "out.mp4",
        hq=True,
        weights_dir=wdir,
    )
    assert "--mosaic-detection-model" in hq_cmd and "v4-accurate" in hq_cmd
    assert str(full) in hq_cmd
    assert "--max-clip-length" in hq_cmd and "240" in hq_cmd
    assert "libx264" in hq_cmd

    fast_cmd = enhance_mod.build_lada_argv(
        "/usr/local/bin/lada-run",
        tmp_path / "in.mp4",
        tmp_path / "out.mp4",
        hq=False,
        weights_dir=wdir,
    )
    assert "v4-fast" in fast_cmd
    assert "libx264" not in fast_cmd

    blend_cmd = enhance_mod.build_texture_blend_argv(tmp_path / "a.mp4", tmp_path / "b.mp4")
    assert "cas=0.35,noise=alls=4:allf=t+u" in blend_cmd


def test_enhance_demosaic_hq_endpoint_and_subtitle_copy(tmp_path, monkeypatch):
    dl = tmp_path / "downloads"
    st = tmp_path / "state"
    dl.mkdir()
    video = dl / "ABC-123.mp4"
    video.write_bytes(b"orig")
    sub = dl / "ABC-123.th.srt"
    sub.write_text("1\n00:00:00,000 --> 00:00:01,000\nสวัสดี\n", encoding="utf-8")

    monkeypatch.setattr(enhance_mod, "lada_bin", lambda: "/fake/lada-run")

    class FakePopen:
        def __init__(self, cmd, **_kw):
            out = Path(cmd[cmd.index("--output") + 1])
            out.write_bytes(b"restored")
            self.stdout = io.StringIO("  50%|#####     | 50/100\n 100%|##########| 100/100\n")
            self.returncode = 0

        def wait(self):
            return 0

    class FakeRunResult:
        returncode = 0
        stderr = ""

    def fake_run(cmd, **_kw):
        Path(cmd[-1]).write_bytes(b"blended-hq")
        return FakeRunResult()

    monkeypatch.setattr(enhance_mod.subprocess, "Popen", FakePopen)
    _patch_run(monkeypatch, fake_run)

    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_port}"
    auth = {"Authorization": "Bearer " + TOKEN}
    try:
        # Invalid preset rejected
        assert _req(base, "/api/library/enhance", {"path": "ABC-123.mp4", "preset": "bad"}, **auth)[0] == 400

        # Valid demosaic_hq accepted
        status, _, raw = _req(
            base,
            "/api/library/enhance",
            {"path": "ABC-123.mp4", "preset": "demosaic_hq"},
            **auth,
        )
        assert status == 202

        for _ in range(40):
            _, _, lraw = _req(base, "/api/library", **auth)
            ldata = json.loads(lraw)
            if ldata["enhance_task"]["status"] == "completed":
                break
            time.sleep(0.05)

        assert ldata["enhance_task"]["status"] == "completed"
        assert ldata["enhance_task"]["output"] == "ABC-123.demosaic-hq.mp4"
        assert (dl / "ABC-123.demosaic-hq.mp4").read_bytes() == b"blended-hq"
        # Matching Thai subtitle copied automatically for the enhanced video
        assert (dl / "ABC-123.demosaic-hq.th.srt").is_file()
    finally:
        srv.shutdown()
        srv.server_close()
        q.close()


def test_smart_scale_and_cinema_upscale_preview_with_gfpgan(tmp_path, monkeypatch):
    assert enhance_mod.compute_smart_scale(720, 1080) == 1.5
    assert enhance_mod.compute_smart_scale(720, 2160) == 3.0
    assert enhance_mod.compute_smart_scale(1080, 1080) == 1.25
    assert enhance_mod.compute_smart_scale(360, 2160) == 4.0

    denoise_cmd = enhance_mod.build_pre_denoise_argv(tmp_path / "a.mp4", tmp_path / "b.mp4", preview_seconds=10)
    assert "-t" in denoise_cmd and "10" in denoise_cmd
    assert any("hqdn3d" in arg for arg in denoise_cmd)

    dl = tmp_path / "downloads"
    st = tmp_path / "state"
    models = tmp_path / "models"
    (models / "face").mkdir(parents=True)
    dl.mkdir()
    (models / "realesr-general-x4v3.pth").write_bytes(b"esr")
    (models / "GFPGANv1.4.pth").write_bytes(b"gfp")
    (models / "face" / "yunet.onnx").write_bytes(b"yunet")

    video = dl / "CLIP-01.mp4"
    video.write_bytes(b"orig")
    (dl / "CLIP-01.th.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nทดสอบ\n", encoding="utf-8")

    monkeypatch.setattr(enhance_mod, "upscale_python", lambda: "/fake/convertor-python")
    monkeypatch.setattr(enhance_mod, "convertor_models_dir", lambda: models)
    monkeypatch.setattr(enhance_mod, "probe_video_metrics", lambda _p: (1280, 720, 30.0))

    stages_called = []

    class FakePopen:
        def __init__(self, cmd, **_kw):
            module = cmd[cmd.index("-m") + 1]
            job_json = json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))
            stages_called.append((module, job_json))
            Path(job_json["output"]).write_bytes(b"stage-out")
            self.stdout = io.StringIO("progress=0.5\nprogress=1.0\n")
            self.returncode = 0

        def wait(self):
            return 0

    class FakeRun:
        returncode = 0
        stderr = ""

    def fake_run(cmd, **_kw):
        Path(cmd[-1]).write_bytes(b"ffmpeg-out")
        return FakeRun()

    monkeypatch.setattr(enhance_mod.subprocess, "Popen", FakePopen)
    _patch_run(monkeypatch, fake_run)

    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_port}"
    auth = {"Authorization": "Bearer " + TOKEN}
    try:
        status, _, _ = _req(
            base,
            "/api/library/enhance",
            {"path": "CLIP-01.mp4", "preset": "upscale_cinema_1080p", "preview": True},
            **auth,
        )
        assert status == 202
        for _ in range(40):
            _, _, lraw = _req(base, "/api/library", **auth)
            ldata = json.loads(lraw)
            if ldata["enhance_task"]["status"] == "completed":
                break
            time.sleep(0.05)

        assert ldata["enhance_task"]["status"] == "completed"
        assert ldata["enhance_task"]["output"] == "CLIP-01.cinema-1080p.preview10s.mp4"
        assert [m for m, _ in stages_called] == ["backend.upscaletool", "backend.facetool"]
        assert stages_called[0][1]["scale"] == 1.5
        assert stages_called[0][1]["temporal"] == 0.025
        assert stages_called[1][1]["strength"] == 0.55
        assert (dl / "CLIP-01.cinema-1080p.preview10s.th.srt").is_file()
    finally:
        srv.shutdown()
        srv.server_close()
        q.close()


def test_demosaic_ultra_timestamp_clip_face_flag_and_compare_split(tmp_path, monkeypatch):
    assert enhance_mod.parse_timestamp_seconds("15:30") == 930.0
    assert enhance_mod.parse_timestamp_seconds("01:02:03") == 3723.0
    assert enhance_mod.parse_timestamp_seconds("45") == 45.0
    with pytest.raises(ValueError):
        enhance_mod.parse_timestamp_seconds("-5")
    with pytest.raises(ValueError):
        enhance_mod.parse_timestamp_seconds("bad:ts")

    trim_cmd = enhance_mod.build_trim_preview_argv(tmp_path / "a.mp4", tmp_path / "b.mp4", 15, start_seconds=90.0)
    assert "-ss" in trim_cmd and "90.000" in trim_cmd and "15" in trim_cmd

    cmp_cmd = enhance_mod.build_compare_hstack_argv(tmp_path / "l.mp4", tmp_path / "r.mp4", tmp_path / "out.mp4")
    assert any("hstack=inputs=2" in arg for arg in cmp_cmd)

    dl = tmp_path / "downloads"
    st = tmp_path / "state"
    dl.mkdir()
    (dl / "DM-01.mp4").write_bytes(b"orig")

    monkeypatch.setattr(enhance_mod, "lada_bin", lambda: "/fake/lada-run")
    seen_lada_cmd = []
    seen_ffmpeg_cmds = []

    class FakeLadaPopen:
        def __init__(self, cmd, **_kw):
            seen_lada_cmd.extend(cmd)
            out = Path(cmd[cmd.index("--output") + 1])
            out.write_bytes(b"restored-ultra")
            self.stdout = io.StringIO(" 50%|#####     | 50/100\n 100%|##########| 100/100\n")
            self.returncode = 0

        def wait(self):
            return 0

    class FakeRunResult:
        returncode = 0
        stderr = ""

    def fake_run(cmd, **_kw):
        seen_ffmpeg_cmds.append(list(cmd))
        Path(cmd[-1]).write_bytes(b"ffmpeg-stage")
        return FakeRunResult()

    monkeypatch.setattr(enhance_mod.subprocess, "Popen", FakeLadaPopen)
    _patch_run(monkeypatch, fake_run)

    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_port}"
    auth = {"Authorization": "Bearer " + TOKEN}
    try:
        status, _, _ = _req(
            base,
            "/api/library/enhance",
            {
                "path": "DM-01.mp4",
                "preset": "demosaic_ultra",
                "preview": False,
                "start_time": "02:30",
                "duration": 15,
                "detect_face_mosaics": True,
                "texture_strength": "crisp",
                "compare_side_by_side": True,
            },
            **auth,
        )
        assert status == 202
        for _ in range(40):
            _, _, lraw = _req(base, "/api/library", **auth)
            ldata = json.loads(lraw)
            if ldata["enhance_task"]["status"] == "completed":
                break
            time.sleep(0.05)

        assert ldata["enhance_task"]["status"] == "completed"
        assert ldata["enhance_task"]["output"] == "DM-01.demosaic-ultra.clip150s-15s.compare.mp4"
        assert "--detect-face-mosaics" in seen_lada_cmd
        assert "--temporary-directory" in seen_lada_cmd
        assert seen_lada_cmd[seen_lada_cmd.index("--max-clip-length") + 1] == "300"
        assert "-crf 17" in seen_lada_cmd[seen_lada_cmd.index("--encoder-options") + 1]
        # 3 ffmpeg stages: trim_clip -> texture_blend (crisp cas=0.48) -> compare_split (hstack)
        assert len(seen_ffmpeg_cmds) == 3
        assert any("cas=0.48" in a for a in seen_ffmpeg_cmds[1])
        assert any("hstack=inputs=2" in a for a in seen_ffmpeg_cmds[2])
    finally:
        srv.shutdown()
        srv.server_close()
        q.close()


def test_multi_segment_deinterlace_30fps_and_checkpoint_resume(tmp_path, monkeypatch):
    # Segment parsing & merging
    segs = enhance_mod.parse_segments_spec("10:00-15:00, 02:00-05:00, 04:50-06:00", total_duration=1200.0)
    assert segs == [(120.0, 360.0), (600.0, 900.0)]
    with pytest.raises(ValueError):
        enhance_mod.parse_segments_spec("05:00-02:00")

    plan = enhance_mod.build_timeline_plan(1200.0, [(120.0, 420.0)], chunk_seconds=180)
    assert [p["action"] for p in plan] == ["copy", "restore", "restore", "copy"]

    prep = enhance_mod.build_demosaic_preprocess_argv(
        tmp_path / "a.mp4", tmp_path / "b.mp4",
        deinterlace=True, cap_30fps=True, start_seconds=60.0, duration=30.0,
    )
    assert any("bwdif" in a and "fps=30" in a for a in prep)

    dl = tmp_path / "downloads"
    st = tmp_path / "state"
    dl.mkdir()
    (dl / "CKPT-01.mp4").write_bytes(b"full-video")

    monkeypatch.setattr(enhance_mod, "lada_bin", lambda: "/fake/lada-run")
    monkeypatch.setattr(enhance_mod, "probe_video_duration", lambda _p: 900.0)

    lada_calls = []
    fail_on_second_lada = {"armed": True}

    class FakeLada:
        def __init__(self, cmd, **_kw):
            lada_calls.append(cmd)
            out = Path(cmd[cmd.index("--output") + 1])
            if fail_on_second_lada["armed"] and len(lada_calls) == 2:
                fail_on_second_lada["armed"] = False
                self.stdout = io.StringIO("interrupted\n")
                self.returncode = 1
            else:
                out.write_bytes(b"restored-chunk")
                self.stdout = io.StringIO(" 100%|##########| 100/100\n")
                self.returncode = 0

        def wait(self):
            return self.returncode

    class FakeRun:
        returncode = 0
        stderr = ""

    def fake_run(cmd, **_kw):
        Path(cmd[-1]).write_bytes(b"ffmpeg-chunk")
        return FakeRun()

    monkeypatch.setattr(enhance_mod.subprocess, "Popen", FakeLada)
    _patch_run(monkeypatch, fake_run)

    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_port}"
    auth = {"Authorization": "Bearer " + TOKEN}
    payload = {
        "path": "CKPT-01.mp4",
        "preset": "demosaic_hq",
        "segments": "01:00-07:00",
        "chunk_minutes": 3,
        "deinterlace": True,
        "cap_30fps": True,
    }
    try:
        # Run 1: fails on 2nd restore chunk, leaving chunk 0 (copy) and chunk 1 (restore) checkpointed
        assert _req(base, "/api/library/enhance", payload, **auth)[0] == 202
        for _ in range(40):
            _, _, lraw = _req(base, "/api/library", **auth)
            ldata = json.loads(lraw)
            if ldata["enhance_task"]["status"] == "failed":
                break
            time.sleep(0.05)
        assert ldata["enhance_task"]["status"] == "failed"
        ckpt_dirs = list(dl.glob(".CKPT-01.dm_ckpt_*"))
        assert len(ckpt_dirs) == 1
        assert (ckpt_dirs[0] / "chunk_0000.mp4").is_file()
        assert (ckpt_dirs[0] / "chunk_0001.mp4").is_file()
        assert len(lada_calls) == 2

        # Run 2: resumes -> skips chunk 0 & chunk 1, runs ONLY 1 more Lada call (total 3, not 4!), cleans ckpt dir
        assert _req(base, "/api/library/enhance", payload, **auth)[0] == 202
        for _ in range(40):
            _, _, lraw = _req(base, "/api/library", **auth)
            ldata = json.loads(lraw)
            if ldata["enhance_task"]["status"] == "completed":
                break
            time.sleep(0.05)
        assert ldata["enhance_task"]["status"] == "completed"
        assert ldata["enhance_task"]["output"] == "CKPT-01.demosaic-hq.segments.mp4"
        assert len(lada_calls) == 3  # 2 from Run 1 + ONLY 1 resumed chunk!
        assert list(dl.glob(".CKPT-01.dm_ckpt_*")) == []
    finally:
        srv.shutdown()
        srv.server_close()
        q.close()


def test_watermark_removal_boxes_argv_frame_and_api(tmp_path, monkeypatch):
    # 1. Box normalization & edge clamping
    with pytest.raises(ValueError):
        enhance_mod.normalize_delogo_boxes([])
    with pytest.raises(ValueError):
        enhance_mod.normalize_delogo_boxes([{"x": 0.1, "y": 0.1, "w": 0.001, "h": 0.1}])
    with pytest.raises(ValueError):
        enhance_mod.normalize_delogo_boxes([{"x": True, "y": 0.1, "w": 0.2, "h": 0.2}])
    boxes = enhance_mod.normalize_delogo_boxes([
        {"x": 0.0, "y": 0.0, "w": 0.2, "h": 0.1},
        {"x": 0.85, "y": 0.9, "w": 0.2, "h": 0.2},
    ])
    assert len(boxes) == 2
    assert boxes[1]["x"] + boxes[1]["w"] <= 1.0001

    # 2. Safe pixel clamping & argv for delogo, blur, solid
    argv_delogo = enhance_mod.build_watermark_remove_argv(
        tmp_path / "in.mp4", tmp_path / "out.mp4",
        width=1920, height=1080, boxes=boxes, mode="delogo",
    )
    vf_delogo = argv_delogo[argv_delogo.index("-vf") + 1]
    assert "delogo=x=1:y=1:w=384:h=108:show=0" in vf_delogo
    assert "delogo=x=1632:y=972:w=287:h=107:show=0" in vf_delogo

    argv_blur = enhance_mod.build_watermark_remove_argv(
        tmp_path / "in.mp4", tmp_path / "out.mp4",
        width=1920, height=1080, boxes=boxes, mode="blur",
    )
    fc_blur = argv_blur[argv_blur.index("-filter_complex") + 1]
    assert "gblur=sigma=18" in fc_blur and "overlay=1632:972" in fc_blur

    argv_solid = enhance_mod.build_watermark_remove_argv(
        tmp_path / "in.mp4", tmp_path / "out.mp4",
        width=1920, height=1080, boxes=boxes, mode="solid",
    )
    assert "drawbox=x=1:y=1" in argv_solid[argv_solid.index("-vf") + 1]

    # 3. End-to-end /api/library/frame + /api/frame/<ticket> + /api/library/enhance remove_watermark
    dl = tmp_path / "downloads"
    st = tmp_path / "state"
    dl.mkdir()
    (dl / "WM-01.mp4").write_bytes(b"fake-mp4")

    monkeypatch.setattr(enhance_mod.shutil, "which", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)
    monkeypatch.setattr(enhance_mod, "probe_video_metrics", lambda _p: (1920, 1080, 30.0))
    monkeypatch.setattr(enhance_mod, "probe_video_duration", lambda _p: 120.0)
    monkeypatch.setattr(
        enhance_mod,
        "extract_frame_jpeg",
        lambda _p, ts=10.0: (b"\xff\xd8\xff\xe0FAKEJPEG", {"width": 1920, "height": 1080, "duration": 120.0, "time": ts}),
    )

    seen_cmds = []

    class FakeFfmpegPopen:
        def __init__(self, cmd, **_kw):
            seen_cmds.append(cmd)
            # Popen is patched process-wide: a Lada command from an earlier test's worker ends in
            # an options string, not an output path, and must not become a file in the repo root.
            if str(cmd[-1]).endswith(".mp4"):
                Path(cmd[-1]).write_bytes(b"clean-mp4")
            self.stdout = io.StringIO("out_time_us=60000000\nprogress=end\n")
            self.stderr = io.StringIO("")
            self.returncode = 0

        def wait(self):
            return 0

    monkeypatch.setattr(enhance_mod.subprocess, "Popen", FakeFfmpegPopen)

    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server("127.0.0.1", 0, TOKEN, q)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{srv.server_port}"
    auth = {"Authorization": "Bearer " + TOKEN}
    try:
        # Frame snapshot ticket
        st_f, _, raw_f = _req(base, "/api/library/frame", {"path": "WM-01.mp4", "time": "00:30"}, **auth)
        assert st_f == 200
        fdata = json.loads(raw_f)
        assert fdata["url"].startswith("/api/frame/")
        assert fdata["time"] == 30.0
        st_img, _, raw_img = _req(base, fdata["url"])
        assert st_img == 200
        assert raw_img.startswith(b"\xff\xd8\xff")

        # Enqueue watermark removal
        st_e, _, _ = _req(base, "/api/library/enhance", {
            "path": "WM-01.mp4",
            "preset": "remove_watermark",
            "delogo_boxes": [{"x": 0.8, "y": 0.05, "w": 0.15, "h": 0.08}],
            "delogo_mode": "delogo",
        }, **auth)
        assert st_e == 202
        for _ in range(40):
            _, _, lraw = _req(base, "/api/library", **auth)
            ldata = json.loads(lraw)
            if ldata["enhance_task"]["status"] == "completed":
                break
            time.sleep(0.05)
        assert ldata["enhance_task"]["status"] == "completed"
        assert ldata["enhance_task"]["output"] == "WM-01.clean.mp4"
        assert any("delogo=" in " ".join(c) for c in seen_cmds)
    finally:
        srv.shutdown()
        srv.server_close()
        q.close()
