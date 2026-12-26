"""Warning before downloading a video that is already on Google Drive."""
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from uav_downloader.web import converter, routes_core
from uav_downloader.web.cloud_index import CloudIndex, video_key
from uav_downloader.web.queue import QueueManager

LISTING = (
    'Stars/SSIS-001 Some title.mp4\nStars/SSIS-001 Some title.jpg\n'
    'Stars/ABW-297-UNCENSORED-LEAK Other.mp4\nUnknown/FC2-PPV-1510788 — thing.mp4\nno code here.mp4\n'
)


@pytest.fixture(autouse=True)
def drive(monkeypatch):
    monkeypatch.setattr(converter, 'gdrive_available', lambda **_kw: True)
    monkeypatch.setattr(converter, 'default_cloud_folder', lambda kind='gdrive': 'converted')


def _index(tmp_path, text=LISTING, code=0, **kw):
    def run(cmd, **_kw):
        return SimpleNamespace(returncode=code, stdout=text.encode())
    return CloudIndex(tmp_path, run=run, autostart=False, **kw)


@pytest.mark.parametrize('text, key', [
    ('https://missav.ws/en/ssis-001', ('ssis-001', False)),
    ('https://missav.ws/th/abw-297-uncensored-leak', ('abw-297', True)),
    ('https://missav.ws/en/fc2-ppv-1510788', ('fc2-ppv-1510788', False)),
    ('FC2-PPV-5018087 — [Uncensored x Personal Filming] title.mp4', ('fc2-ppv-5018087', False)),
    ('https://hanime1.me/watch?v=123', None),
])
def test_video_key(text, key):
    assert video_key(text) == key


def test_refresh_finds_videos_and_survives_restart(tmp_path):
    index = _index(tmp_path)
    assert index.find('https://missav.ws/en/ssis-001') == ''
    assert index.refresh()
    for idx in (index, _index(tmp_path)):  # the second one only reads the saved file
        assert idx.find('https://missav.ws/en/ssis-001') == 'converted/Stars/SSIS-001 Some title.mp4'
        assert idx.find('https://missav.ws/en/fc2-ppv-1510788')
        assert idx.find('https://missav.ws/en/abw-297') == ''  # only the uncensored release is there
        assert idx.find('https://missav.ws/en/abw-297-uncensored-leak')
        assert idx.find('https://missav.ws/en/zzz-999') == ''


@pytest.mark.parametrize('name, owned', [
    ('SSIS-001.trim.mp4', False), ('SSIS-001.trim_1766700000.mp4', False),
    ('SSIS-001.demosaic.preview10s.mp4', False), ('SSIS-001.clip5s-60s.compare.mp4', False),
    ('SSIS-001.converted.mp4', True), ('SSIS-001 Trim the hedge.mp4', True),
])
def test_a_clip_is_not_the_film(tmp_path, name, owned):
    index = _index(tmp_path)
    index.add('converted/' + name)
    assert bool(index.find('https://missav.ws/en/ssis-001')) is owned


def test_failed_listing_keeps_the_last_good_one(tmp_path):
    assert _index(tmp_path).refresh()
    broken = _index(tmp_path, text='', code=3)
    assert broken.refresh() is False and broken.find('https://missav.ws/en/ssis-001')


def test_damaged_state_file_is_ignored(tmp_path):
    (tmp_path / 'cloud_index.json').write_text('[1, 2', encoding='utf-8')
    assert _index(tmp_path).find('https://missav.ws/en/ssis-001') == ''


def test_export_finished_during_a_listing_is_kept(tmp_path):
    index = _index(tmp_path)

    def run(cmd, **_kw):
        index.add('converted/NEW-123 x.mp4')
        return SimpleNamespace(returncode=0, stdout=LISTING.encode())

    index._run = run
    assert index.refresh()
    assert index.find('https://missav.ws/en/new-123') and index.find('https://missav.ws/en/ssis-001')
    saved = json.loads((tmp_path / 'cloud_index.json').read_text(encoding='utf-8'))
    assert 'converted/NEW-123 x.mp4' in saved['names']


def test_finished_export_reports_the_video(tmp_path, monkeypatch):
    root = tmp_path / 'media'
    (root / 'Star').mkdir(parents=True)
    (root / 'Star' / 'NEW-123.mp4').write_bytes(b'x')
    done, seen = threading.Event(), []
    monkeypatch.setattr(converter, '_upload_file_to_gdrive', lambda *_a, **_kw: None)
    runner = converter.CloudExportRunner(root)
    runner.on_uploaded = lambda path: (seen.append(path), done.set())
    runner.enqueue('Star/NEW-123.mp4', 'gdrive')
    assert done.wait(5) and seen == ['converted/Star/NEW-123.mp4']


def test_queue_skips_drive_videos_unless_allowed(tmp_path):
    index = _index(tmp_path)
    index.refresh()
    q = QueueManager(tmp_path / 'dl', tmp_path / 'state', runner=lambda *a: True, autostart=False)
    q.find_in_cloud = index.find
    try:
        jobs = [{'url': 'https://jable.tv/videos/ssis-001/'}, {'url': 'https://jable.tv/videos/new-123/'}]
        added, dups = q.add_checked(jobs)
        assert [j['url'] for j in added] == ['https://jable.tv/videos/new-123/']
        assert dups[0]['cloud'] is True and 'Already on Google Drive: converted/Stars/' in dups[0]['reason']
        added, dups = q.add_checked(jobs, allow_cloud=True)
        assert [j['url'] for j in added] == ['https://jable.tv/videos/ssis-001/']
        assert dups[0]['cloud'] is False  # already queued: allow_cloud does not override that
    finally:
        q.close()


def test_route_accepts_only_a_boolean_allow_cloud():
    calls = []
    ctx = SimpleNamespace(queue=SimpleNamespace(
        add_checked=lambda jobs, **kw: calls.append(kw) or ([], [])))
    req = SimpleNamespace(_send=lambda *_a: None)
    routes_core._queue_add(req, {'jobs': []}, ctx)
    routes_core._queue_add(req, {'jobs': [], 'allow_cloud': True}, ctx)
    assert calls == [{'allow_cloud': False}, {'allow_cloud': True}]
    for bad in ({'jobs': [], 'allow_cloud': 1}, {'jobs': [], 'x': 1}, {'allow_cloud': True}):
        with pytest.raises(ValueError):
            routes_core._queue_add(req, bad, ctx)


def test_page_asks_before_downloading_again():
    js = (Path(converter.__file__).parent / 'static/js/queue.js').read_text(encoding='utf-8')
    handler = js.split('$("add").onclick', 1)[1]
    assert handler.index('confirm(onDrive.size') < handler.index('allow_cloud:true')
