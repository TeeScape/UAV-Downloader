import http.client
import io
import json
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from uav_downloader.web import converter as conv_mod
from uav_downloader.web import enhance as enhance_mod
from uav_downloader.web import pikpak as pikpak_mod
from uav_downloader.web.library import VIDEO_EXTENSIONS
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


def test_video_extensions_include_legacy_formats():
    for ext in (".mkv", ".avi", ".wmv", ".flv", ".mov", ".m4v", ".mpg", ".mpeg", ".mp4"):
        assert ext in VIDEO_EXTENSIONS


def test_build_convert_argv_smart_and_presets(tmp_path):
    src = tmp_path / "movie.mkv"
    dst = tmp_path / "movie.mp4"

    # Compatible H.264 + AAC -> instant remux
    argv, strategy = conv_mod.build_convert_argv(
        src, dst, "mp4_smart",
        {"vcodec": "h264", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "aac"},
    )
    assert strategy == "smart_remux"
    assert argv[argv.index("-c:v") + 1] == "copy"
    assert argv[argv.index("-c:a") + 1] == "copy"
    assert "+faststart" in argv

    # Compatible video + AC3 audio -> copy video, transcode audio only
    argv, strategy = conv_mod.build_convert_argv(
        src, dst, "mp4_smart",
        {"vcodec": "h264", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "ac3"},
    )
    assert strategy == "smart_video_copy_audio_aac"
    assert argv[argv.index("-c:v") + 1] == "copy"
    assert argv[argv.index("-c:a") + 1] == "aac"

    # Legacy AVI (xvid/mpeg4 + mp3) -> transcode to H.264 + AAC
    argv, strategy = conv_mod.build_convert_argv(
        tmp_path / "old.avi", dst, "mp4_smart",
        {"vcodec": "mpeg4", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "mp3"},
    )
    assert strategy == "smart_transcode_h264"
    assert argv[argv.index("-c:v") + 1] == "libx264"
    assert argv[argv.index("-c:a") + 1] == "aac"

    # 1080p preset
    argv, strategy = conv_mod.build_convert_argv(src, dst, "mp4_h264_1080p")
    assert strategy == "transcode_h264_1080p"
    assert "scale=-2:'min(ih,1080)'" in argv

    # HEVC preset (QuickTime-friendly hvc1 tag)
    argv, strategy = conv_mod.build_convert_argv(src, dst, "mp4_hevc")
    assert strategy == "transcode_hevc"
    assert "libx265" in argv and "hvc1" in argv


@pytest.fixture
def conv_web(tmp_path):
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


def test_convert_avi_to_mp4_and_export_both_clouds(conv_web, monkeypatch):
    base, dl = conv_web
    auth = {"Authorization": "Bearer " + TOKEN}

    actress = dl / "Ishikawa Mio"
    actress.mkdir()
    src_avi = actress / "OLD-001.avi"
    src_avi.write_bytes(b"avi-data")
    sub = actress / "OLD-001.th.srt"
    sub.write_text("1\n00:00:00,000 --> 00:00:02,000\nสวัสดี\n", encoding="utf-8")

    monkeypatch.setattr(conv_mod.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        conv_mod, "probe_streams",
        lambda _p: {"vcodec": "mpeg4", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "mp3", "duration_s": 10.0},
    )
    monkeypatch.setattr(pikpak_mod, "available", lambda: True)
    monkeypatch.setattr(conv_mod, "gdrive_available", lambda fresh=False: True)

    uploaded_pp = []
    uploaded_gd = []

    class FakeConvertPopen:
        def __init__(self, cmd, **_kw):
            if "ffmpeg" in cmd[0]:
                Path(cmd[-1]).write_bytes(b"mp4-converted-bytes")
                self.stdout = io.StringIO("out_time_us=5000000\nout_time_us=10000000\nprogress=end\n")
                self.stderr = None
                self.returncode = 0
            elif "rclone" in cmd[0]:
                uploaded_gd.append((Path(cmd[2]).name, cmd[3]))
                self.stdout = None
                self.stderr = io.StringIO("Transferred: 100%\n")
                self.returncode = 0
            elif "pikpak" in cmd[0]:
                uploaded_pp.append((Path(cmd[2]).name, cmd[cmd.index("-p") + 1]))
                self.stdout = None
                self.stderr = None
                self.returncode = 0
            else:
                raise AssertionError(f"Unexpected cmd: {cmd}")

        def wait(self, timeout=None):
            return 0

    def fake_pikpak_cli(*args, **_kw):
        if args[0] == "ls":
            return json.dumps({"files": [{"id": "fld_conv", "name": "converted", "kind": "drive#folder"}]})
        if args[0] == "mkdir":
            return json.dumps({"id": "fld_actress"})
        raise AssertionError(f"Unexpected pikpak cli: {args}")

    monkeypatch.setattr(conv_mod.subprocess, "Popen", FakeConvertPopen)
    monkeypatch.setattr(pikpak_mod, "run_cli", fake_pikpak_cli)

    # Reject bad preset
    assert _req(base, "/api/library/convert", {"path": "Ishikawa Mio/OLD-001.avi", "preset": "nope"}, **auth)[0] == 400

    # Convert AVI -> MP4 and delete source AVI
    status, _, _ = _req(
        base,
        "/api/library/convert",
        {"path": "Ishikawa Mio/OLD-001.avi", "preset": "mp4_smart", "delete_source": True},
        **auth,
    )
    assert status == 202

    for _ in range(40):
        _, _, raw = _req(base, "/api/library", **auth)
        data = json.loads(raw)
        if data["convert_task"]["status"] == "completed":
            break
        time.sleep(0.05)

    assert data["convert_task"]["status"] == "completed"
    assert data["convert_task"]["output"] == "Ishikawa Mio/OLD-001.mp4"
    assert (actress / "OLD-001.mp4").is_file()
    assert not src_avi.exists()

    # Export MP4 + matching .th.srt to both PikPak & Google Drive
    status, _, _ = _req(
        base,
        "/api/library/export",
        {"path": "Ishikawa Mio/OLD-001.mp4", "dest": "both", "include_subtitles": True},
        **auth,
    )
    assert status == 202

    for _ in range(40):
        _, _, raw = _req(base, "/api/library", **auth)
        data = json.loads(raw)
        if data["export_task"]["status"] == "completed":
            break
        time.sleep(0.05)

    assert data["export_task"]["status"] == "completed"
    assert data["export_task"]["file_count"] == 2
    assert {name for name, _ in uploaded_pp} == {"OLD-001.mp4", "OLD-001.th.srt"}
    assert {name for name, _ in uploaded_gd} == {"OLD-001.mp4", "OLD-001.th.srt"}
    assert any(dest.startswith("gdrive:converted/Ishikawa Mio/") for _, dest in uploaded_gd)


def test_pikpak_pull_full_pipeline_convert_upscale_export(conv_web, monkeypatch):
    base, dl = conv_web
    auth = {"Authorization": "Bearer " + TOKEN}

    monkeypatch.setattr(pikpak_mod, "available", lambda: True)
    monkeypatch.setattr(conv_mod, "gdrive_available", lambda fresh=False: True)
    monkeypatch.setattr(conv_mod.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        conv_mod, "probe_streams",
        lambda _p: {"vcodec": "h264", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "aac", "duration_s": 5.0},
    )
    models = dl.parent / "models"
    models.mkdir()
    (models / "realesr-animevideov3.pth").write_bytes(b"m")
    monkeypatch.setattr(enhance_mod, "upscale_python", lambda: "/fake/python")
    monkeypatch.setattr(enhance_mod, "convertor_models_dir", lambda: models)

    exported_files = []

    def fake_pp_cli(*args, **_kw):
        if args[0] == "get":
            return json.dumps({
                "id": "mkv_1", "name": "SHOW-10.mkv", "kind": "drive#file",
                "size": "100", "mime_type": "video/x-matroska",
            })
        if args[0] == "ls":
            return json.dumps({"files": [{"id": "fld_conv", "name": "converted", "kind": "drive#folder"}]})
        return json.dumps({"id": "fld_new"})

    class FakePopen:
        def __init__(self, cmd, **_kw):
            self.returncode = 0
            self.stdout = None
            self.stderr = None
            if "-m" in cmd:
                job = json.loads(Path(cmd[-1]).read_text(encoding="utf-8"))
                Path(job["output"]).write_bytes(b"upscaled-mp4")
                self.stdout = io.StringIO("progress=1.0\n")
            elif "ffmpeg" in cmd[0]:
                Path(cmd[-1]).write_bytes(b"mp4-remuxed")
                self.stdout = io.StringIO("out_time_us=5000000\nprogress=end\n")
            elif "rclone" in cmd[0]:
                exported_files.append(("gdrive", Path(cmd[2]).name))
                self.stderr = io.StringIO("100%\n")
            elif "pikpak" in cmd[0] and len(cmd) > 1 and cmd[1] == "upload":
                exported_files.append(("pikpak", Path(cmd[2]).name))
            elif "-o" in cmd:
                Path(cmd[cmd.index("-o") + 1]).write_bytes(b"mkv-raw")
            else:
                raise AssertionError(f"Unexpected subprocess command: {cmd}")

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(pikpak_mod, "run_cli", fake_pp_cli)
    monkeypatch.setattr(conv_mod.subprocess, "Popen", FakePopen)

    status, _, _ = _req(
        base,
        "/api/pikpak/pull",
        {
            "id": "mkv_1",
            "folder": "",
            "subtitle_mode": "none",
            "convert_preset": "mp4_smart",
            "enhance_preset": "upscale_anime_2x",
            "export_dest": "both",
            "delete_source": True,
        },
        **auth,
    )
    assert status == 202

    for _ in range(60):
        _, _, raw = _req(base, "/api/library", **auth)
        data = json.loads(raw)
        if (
            data["convert_task"]["status"] == "completed"
            and data["enhance_task"]["status"] == "completed"
            and data["export_task"]["status"] == "completed"
        ):
            break
        time.sleep(0.05)

    assert data["convert_task"]["status"] == "completed"
    assert data["enhance_task"]["status"] == "completed"
    assert data["export_task"]["status"] == "completed"
    # Final upscaled MP4 (not raw MKV) was exported to both PikPak & Google Drive!
    assert ("pikpak", "SHOW-10.upscale2x-fast.mp4") in exported_files
    assert ("gdrive", "SHOW-10.upscale2x-fast.mp4") in exported_files
    assert not (dl / "SHOW-10.mkv").exists()


def test_gdrive_available_reads_rclone_config(tmp_path, monkeypatch):
    cfg = tmp_path / "rclone.conf"
    monkeypatch.setattr(conv_mod.shutil, "which", lambda _name: "/usr/bin/rclone")
    monkeypatch.setenv("RCLONE_CONFIG", str(cfg))
    monkeypatch.delenv("UAV_GDRIVE_REMOTE", raising=False)
    monkeypatch.delenv("CONVERTOR_GDRIVE_REMOTE", raising=False)
    monkeypatch.delenv("RCLONE_CONFIG_GDRIVE_TYPE", raising=False)

    assert conv_mod.gdrive_available(fresh=True) is False
    cfg.write_text("[other]\ntype = s3\n", encoding="utf-8")
    assert conv_mod.gdrive_available(fresh=True) is False
    cfg.write_text("[gdrive]\ntype = drive\ntoken = {\"access_token\":\"x%y\"}\n", encoding="utf-8")
    assert conv_mod.gdrive_available(fresh=True) is True


def test_build_convert_argv_mux_softsub_and_burn_hardsub(tmp_path):
    src = tmp_path / "SHOW-01.mp4"
    dst = tmp_path / "SHOW-01.out.mp4"
    sub = tmp_path / "SHOW-01.th.srt"
    sub.write_text("1\n00:00:01,000 --> 00:00:02,000\nสวัสดี\n", encoding="utf-8")

    # Softsub mux with compatible H.264 + AAC -> copy streams + mov_text + tha
    argv, strategy = conv_mod.build_convert_argv(
        src, dst, "mux_softsub",
        {"vcodec": "h264", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "aac"},
        sub_path=sub,
    )
    assert strategy == "mux_softsub_copy"
    assert "-c:s" in argv and argv[argv.index("-c:s") + 1] == "mov_text"
    assert "language=tha" in argv
    assert argv[argv.index("-c:v") + 1] == "copy"

    # Hardsub burn-in -> libx264 + subtitles filter with FontSize
    argv_h, strategy_h = conv_mod.build_convert_argv(
        src, dst, "burn_hardsub",
        {"vcodec": "h264", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "aac"},
        sub_path=sub,
        font_size=26,
    )
    assert strategy_h == "burn_hardsub"
    assert argv_h[argv_h.index("-c:v") + 1] == "libx264"
    vf_arg = argv_h[argv_h.index("-vf") + 1]
    assert "subtitles=" in vf_arg and "FontSize=26" in vf_arg


def test_build_convert_argv_trim_lossless(tmp_path):
    src = tmp_path / "CLIP-01.mp4"
    dst = tmp_path / "CLIP-01.trim.mp4"

    argv, strategy = conv_mod.build_convert_argv(
        src, dst, "trim_lossless", start_time=15.0, end_time=120.5,
    )
    assert strategy == "trim_lossless_copy"
    assert argv[argv.index("-ss") + 1] == "15.000"
    assert argv[argv.index("-t") + 1] == "105.500"
    assert argv[argv.index("-c") + 1] == "copy"
    assert "-avoid_negative_ts" in argv

    with pytest.raises(ValueError, match="End time must be greater"):
        conv_mod.build_convert_argv(src, dst, "trim_lossless", start_time=30.0, end_time=10.0)
    with pytest.raises(ValueError, match="Specify a start time"):
        conv_mod.build_convert_argv(src, dst, "trim_lossless", start_time=0.0, end_time=None)

