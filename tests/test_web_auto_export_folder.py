"""The Google Drive folder of automatic exports: Downloads and Watch hand it down to the upload."""
import pytest

from uav_downloader.web import converter, enhance
from uav_downloader.web.drive_target import drive_args, drive_join, is_picked, picked_target
from uav_downloader.web.queue import QueueManager, validate_job
from uav_downloader.web.runner_pause import ExportStep, MuxStep
from uav_downloader.web.server import make_server
from uav_downloader.web.watch import WatchManager

URL = 'https://jable.tv/videos/abc-123/'
FOLDER = '{1AbCdEfGhIjK}/Movies//New'


@pytest.mark.parametrize('value, dest, expected', [
    ('', 'gdrive', ''), ('  ', 'gdrive', ''), (FOLDER, 'both', FOLDER), (FOLDER, 'pikpak', ''), (FOLDER, 'none', ''),
    ('/', 'gdrive', '//'), ('/New/Set', 'gdrive', '//New/Set'), ('//New/Set', 'gdrive', '//New/Set')])
def test_the_folder_is_checked_and_marked_as_chosen(value, dest, expected):
    assert picked_target(value, dest) == expected
    assert not expected or is_picked(expected)


def test_the_longest_folder_can_be_loaded_again():
    text = '/'.join(['a' * 249] * 4)[:1000]
    for value in (text.ljust(1000, 'b'), '/' + text[:999]):
        saved = picked_target(value, 'gdrive')
        assert picked_target(saved, 'gdrive') == saved
    with pytest.raises(ValueError):
        picked_target(text.ljust(1000, 'b') + 'c', 'gdrive')


def test_a_typed_folder_is_not_marked_as_chosen():
    assert not is_picked('/Movies') and not is_picked('Movies') and not is_picked('')


def test_a_marked_folder_still_addresses_the_same_place():
    assert drive_args('g', drive_join('//New', 'A')) == ['g:New/A']
    assert drive_args('g', drive_join('//', 'A')) == ['g:A']


@pytest.mark.parametrize('bad', ['a/../b', 5, None, ['x'], 'a\nb', 'x/' * 600])
def test_a_bad_folder_is_refused(bad):
    with pytest.raises(ValueError):
        validate_job({'url': URL, 'auto_export': 'gdrive', 'export_folder': bad})


def test_the_queue_keeps_the_folder_over_a_restart(tmp_path):
    q = QueueManager(tmp_path / 'o', tmp_path / 's', autostart=False)
    q.add([{'url': URL, 'auto_export': 'gdrive', 'export_folder': FOLDER}])
    q.close()
    again = QueueManager(tmp_path / 'o', tmp_path / 's', autostart=False)
    assert again._jobs[0]['export_folder'] == FOLDER
    again.close()


@pytest.fixture
def finish(tmp_path, monkeypatch):
    calls = []
    for name, cls in (('export', converter.CloudExportRunner), ('convert', converter.ConvertRunner), ('enhance', enhance.EnhanceRunner)):
        monkeypatch.setattr(cls, 'enqueue', lambda self, *a, _n=name, **k: calls.append((_n, a, k)))
    q = QueueManager(tmp_path / 'out', tmp_path / 'state', autostart=False)
    server = make_server('127.0.0.1', 0, 'test-only-Z9k2W5m8P3r6D1v4J7x0N2c5', q)
    job = {'url': URL, 'output_path': 'v.mp4', 'auto_export': 'gdrive', 'export_folder': FOLDER}
    yield lambda **more: (calls.clear(), q._on_job_complete({**job, **more}), calls[0])[2]
    server.server_close()
    q.close()


def test_every_path_after_a_download_gets_the_folder(finish):
    assert finish()[2]['remote_folder'] == FOLDER
    assert finish(auto_mux='softsub')[2]['export_folder'] == FOLDER
    step = finish(auto_enhance='demosaic_hq')[2]['on_complete']
    assert isinstance(step, ExportStep) and step.spec['folder'] == FOLDER
    step = finish(auto_enhance='demosaic_hq', auto_mux='softsub')[2]['on_complete']
    assert isinstance(step, MuxStep) and step.spec['folder'] == FOLDER
    name, _, kw = finish(export_folder='')
    assert name == 'export' and kw['remote_folder'] == ''


def test_a_mux_step_saved_before_the_folder_existed_still_loads():
    assert MuxStep(None, **{'mux': 'mux_softsub', 'dest': 'gdrive', 'delete_after': True}).spec['folder'] == ''


@pytest.mark.parametrize('folder, drive', [('//', 'Yua'), ('//New', 'New/Yua'), (FOLDER, '{1AbCdEfGhIjK}/Movies//New/Yua')])
def test_both_clouds_uses_the_folder_on_drive_only(tmp_path, monkeypatch, folder, drive):
    from uav_downloader.web import pikpak
    monkeypatch.setattr(pikpak, 'available', lambda: True)
    monkeypatch.setattr(converter, 'gdrive_available', lambda: True)
    monkeypatch.setattr(converter, 'check_drive_folder', lambda _t: None)
    seen = {}
    monkeypatch.setattr(converter, 'ensure_pikpak_folder', lambda p: seen.update(pikpak=p) or 'id')
    monkeypatch.setattr(converter, '_upload_file_to_pikpak', lambda *a, **k: None)
    monkeypatch.setattr(converter, '_upload_file_to_gdrive', lambda f, p, **k: seen.update(gdrive=p, keep=k.get('keep_existing')))
    (tmp_path / 'Yua').mkdir()
    (tmp_path / 'Yua' / 'v.mp4').write_bytes(b'x')
    runner = converter.CloudExportRunner(tmp_path)
    runner.enqueue('Yua/v.mp4', 'both', remote_folder=folder)
    runner._thread.join(10)
    assert seen == {'pikpak': 'converted/Yua', 'gdrive': drive, 'keep': True}


def test_a_watch_hands_its_folder_to_new_videos(tmp_path):
    q = QueueManager(tmp_path / 'o', tmp_path / 's', autostart=False)
    pages = [[{'url': 'https://jable.tv/videos/old-001/', 'title': 'OLD-001'}], [{'url': URL, 'title': 'ABC-123'}]]
    (tmp_path / 'w').mkdir()
    make = lambda: WatchManager(tmp_path / 'w', q, fetcher=lambda s, u: pages.pop(0), autostart=False)
    w = make()
    row = w.add({'url': 'https://jable.tv/models/x/', 'auto_export': 'gdrive', 'export_folder': FOLDER})['watches'][0]
    assert row['export_folder'] == FOLDER
    w.check(row['id'])
    w = make()
    assert w.check(row['id']) == 1 and q._jobs[0]['export_folder'] == FOLDER
    assert w.update(row['id'], {'export_folder': '/B'})['watches'][0]['export_folder'] == '//B'
    assert w.update(row['id'], {'auto_export': 'pikpak'})['watches'][0]['export_folder'] == ''
    with pytest.raises(ValueError):
        w.update(row['id'], {'export_folder': '../x'})
    q.close()
