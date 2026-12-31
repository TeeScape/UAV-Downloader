"""An upright phone video is stored lying down with a rotation; zones must land where they were drawn."""
import shutil
import subprocess

import pytest

from uav_downloader.web import enhance

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg missing")


def _ff(*args):
    return subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *map(str, args)], capture_output=True)


@pytest.fixture
def clip(tmp_path):
    flat = tmp_path / "flat.mp4"
    assert _ff("-f", "lavfi", "-i", "color=white:s=320x160:d=0.5:r=10", "-pix_fmt", "yuv420p", flat).returncode == 0

    def make(degrees):
        out = tmp_path / f"r{degrees}.mp4"
        if _ff("-display_rotation", degrees, "-i", flat, "-c", "copy", out).returncode:
            pytest.skip("this ffmpeg cannot write a rotation")
        return out
    return make


@pytest.mark.parametrize("degrees,size", [(0, (320, 160)), (90, (160, 320)), (-90, (160, 320)), (180, (320, 160))])
def test_size_is_the_one_on_screen(clip, degrees, size):
    assert enhance.probe_video_metrics(clip(degrees))[:2] == size


def test_zone_lands_where_it_was_drawn(clip, tmp_path):
    src, out = clip(90), tmp_path / "out.mp4"
    w, h, _ = enhance.probe_video_metrics(src)
    box = {"x": 0.5, "y": 0.25, "w": 0.25, "h": 0.25}
    subprocess.run(enhance.build_watermark_remove_argv(src, out, width=w, height=h, boxes=[box], mode="solid"),
                   check=True, capture_output=True)
    assert enhance.probe_video_metrics(out)[:2] == (160, 320)
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(out), "-frames:v", "1", "-pix_fmt", "gray",
                          "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    dark = [(i % 160, i // 160) for i, v in enumerate(raw) if v < 100]
    xs, ys = [p[0] for p in dark], [p[1] for p in dark]
    assert abs(min(xs) - 80) <= 2 and abs(max(xs) - 119) <= 2      # no black bars, zone in place
    assert abs(min(ys) - 80) <= 2 and abs(max(ys) - 159) <= 2


@pytest.mark.parametrize("size,preset,scale", [
    ((720, 1280), "upscale_cinema_1080p", 1.5),     # upright: 1080x1920, not 900x1600
    ((1280, 720), "upscale_cinema_1080p", 1.5),
    ((360, 640), "upscale_cinema_1080p", 3.0),
    ((720, 1280), "upscale_cinema_4k", 3.0),
    ((1080, 1920), "upscale_cinema_1080p", 1.25),   # already there: only the detail pass
])
def test_cinema_size_counts_the_short_side(tmp_path, monkeypatch, size, preset, scale):
    (tmp_path / "clip.mp4").write_bytes(b"x")
    runner, asked = enhance.EnhanceRunner(tmp_path), []
    monkeypatch.setattr(enhance, "probe_video_metrics", lambda _p: (*size, 30.0))
    monkeypatch.setattr(runner, "_run_ffmpeg_checked", lambda *a, **k: None)
    monkeypatch.setattr(runner, "_run_face_restore", lambda *a, **k: False)
    monkeypatch.setattr(runner, "_run_upscale", lambda *a, **k: asked.append(k["scale"]))
    runner._run_one(tmp_path / "clip.mp4", "clip.mp4", preset)
    assert asked == [scale]
