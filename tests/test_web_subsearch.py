import os

import pytest

from uav_downloader.web.library import scan_library
from uav_downloader.web.subsearch import SubtitleSearch, parse_cues

SRT_TH = """1
00:00:01,000 --> 00:00:02,500
สวัสดีครับ

2
00:01:05,200 --> 00:01:07,000
<i>ผมชื่อ มิคามิ</i>

bad block without timing

3
01:02:03,4 --> 01:02:05,000
ลาก่อน
"""
SRT_JA = "﻿1\r\n00:00:10,000 --> 00:00:12,000\r\nありがとう　ございます\r\n"


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / 'dl'
    (root / 'A').mkdir(parents=True)
    (root / 'A' / 'IPZ-209 x.mp4').write_bytes(b'0')
    (root / 'A' / 'IPZ-209 x.th.srt').write_text(SRT_TH, encoding='utf-8')
    (root / 'A' / 'IPZ-209 x.ja.srt').write_text(SRT_JA, encoding='utf-8')
    (root / 'B.mp4').write_bytes(b'0')
    return root


def _videos(root):
    return scan_library(root)['videos']


def test_parse_cues_lenient():
    cues = parse_cues(SRT_TH)
    assert [round(c[0], 1) for c in cues] == [1.0, 65.2, 3723.4]
    assert cues[1][2] == 'ผมชื่อ มิคามิ'                        # tags stripped
    assert parse_cues('') == [] and parse_cues('garbage\n\nmore') == []


def test_search_thai_japanese_spacing_and_lang(lib):
    s = SubtitleSearch(lib)
    res = s.search(_videos(lib), 'ผมชื่อมิคามิ')                   # spacing differs from the file
    assert res['total_hits'] == 1 and res['results'][0]['path'] == 'A/IPZ-209 x.mp4'
    hit = res['results'][0]['hits'][0]
    assert hit['start'] == 65.2 and hit['lang'] == 'th' and hit['sub'] == 'A/IPZ-209 x.th.srt'
    assert s.search(_videos(lib), 'ありがとうございます')['total_hits'] == 1   # full-width space
    assert s.search(_videos(lib), 'ありがとう', lang='th')['total_hits'] == 0
    assert s.search(_videos(lib), 'nothing here')['results'] == []
    for bad, lang in (('x', ''), ('a' * 81, ''), (5, ''), ('ok ok', 'xx')):
        with pytest.raises(ValueError):
            s.search(_videos(lib), bad, lang)


def test_cache_refreshes_on_change_and_limits(lib):
    s = SubtitleSearch(lib)
    assert s.search(_videos(lib), 'ลาก่อน')['total_hits'] == 1
    p = lib / 'A' / 'IPZ-209 x.th.srt'
    body = ''.join(f'{i}\n00:00:{i:02d},000 --> 00:00:{i:02d},500\nลาก่อน {i}\n\n' for i in range(1, 20))
    p.write_text(body, encoding='utf-8')
    os.utime(p, ns=(p.stat().st_mtime_ns + 10**9,) * 2)
    res = s.search(_videos(lib), 'ลาก่อน')
    assert len(res['results'][0]['hits']) == 8 and res['results'][0]['more'] is True


def test_rejects_paths_outside_root(lib, tmp_path):
    (tmp_path / 'secret.srt').write_text(SRT_TH, encoding='utf-8')
    s = SubtitleSearch(lib)
    fake = [{'path': 'B.mp4', 'name': 'B.mp4', 'subtitles': [{'lang': 'th', 'path': '../secret.srt'}]}]
    assert s.search(fake, 'สวัสดี')['results'] == []
