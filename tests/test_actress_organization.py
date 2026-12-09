import json
import os

from uav_downloader.sites.base import M3U8Crawler
from uav_downloader.sites.jabletv import SiteJableTV
from uav_downloader.sites.missav import SiteMissAV
from uav_downloader.web import queue as web_queue


class _DummySite(M3U8Crawler):
    website_dirname_pattern = r"https://example\.com/v/([a-z0-9_-]+)/\Z"

    def __init__(self, url, actresses=(), **kwargs):
        self._preset_actresses = list(actresses)
        super().__init__(url, **kwargs)

    def get_url_infos(self):
        self._targetName = "ABC-123 Sample Video"
        self._imageUrl = "https://example.com/thumb.jpg"
        self._m3u8url = "https://example.com/stream.m3u8"
        self._actresses = list(self._preset_actresses)


def test_jabletv_parse_actresses():
    html = """
    <div class="models">
      <a href="https://jable.tv/models/yua-mikami/"><span class="placeholder" title="三上悠亜"></span></a>
      <a href="https://jable.tv/models/eimi-fukada/"><img title="深田えいみ" /></a>
      <a href="https://jable.tv/models/yua-mikami/">三上悠亜</a>
    </div>
    """
    assert SiteJableTV._parse_actresses(html) == ["三上悠亜", "深田えいみ"]


def test_missav_parse_actresses():
    html = """
    <nav><a href="https://missav.ai/actresses">女優</a></nav>
    <div class="space-y-2">
      <a href="https://missav.ai/actresses/remu-suzumori">涼森れむ</a>
      <a href="https://missav.ai/actresses/momo-sakura">桜空もも</a>
    </div>
    """
    assert SiteMissAV._parse_actresses(html) == ["涼森れむ", "桜空もも"]


def test_organize_by_actress_folder_and_metadata(tmp_path):
    site = _DummySite(
        "https://example.com/v/abc-123/",
        actresses=["三上悠亜", "深田えいみ"],
        savepath=str(tmp_path),
        silence=True,
        organize_by_actress=True,
    )
    assert site.actresses() == ("三上悠亜", "深田えいみ")
    assert site.primary_actress() == "三上悠亜"
    assert site.dest_folder() == os.path.join(str(tmp_path), "三上悠亜")
    assert site._get_video_savename().startswith(os.path.join(str(tmp_path), "三上悠亜"))

    site._create_dest_folder()
    meta_path = site._get_metadata_savename()
    assert os.path.isfile(meta_path)
    meta = json.loads(open(meta_path, encoding="utf-8").read())
    assert meta["actresses"] == ["三上悠亜", "深田えいみ"]
    assert meta["primary_actress"] == "三上悠亜"


def test_organize_by_actress_unknown_fallback_and_disabled(tmp_path):
    unknown = _DummySite(
        "https://example.com/v/abc-124/",
        actresses=[],
        savepath=str(tmp_path),
        silence=True,
        organize_by_actress=True,
    )
    assert unknown.dest_folder() == os.path.join(str(tmp_path), "Unknown")

    flat = _DummySite(
        "https://example.com/v/abc-125/",
        actresses=["三上悠亜"],
        savepath=str(tmp_path),
        silence=True,
        organize_by_actress=False,
    )
    assert flat.dest_folder() == str(tmp_path)


def test_web_queue_validate_job_organize_by_actress():
    job = web_queue.validate_job({
        "url": "https://jable.tv/videos/abc-123/",
        "resolution": "highest",
        "max_workers": 4,
        "speed_limit_mib": 0,
        "organize_by_actress": True,
    })
    assert job["organize_by_actress"] is True
