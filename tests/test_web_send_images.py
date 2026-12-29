"""Pictures can be sent to Google Drive from PikPak and from the Files tab."""
import io
import os
import stat
import sys
import threading
import time

import pytest

from uav_downloader.web import converter, pikpak
from uav_downloader.web.history import HistoryLog
from uav_downloader.web.photo_batch import PhotoBatch


class Alerts:
    def __init__(self):
        self.sent = []

    def notify(self, *args):
        self.sent.append(args)


def _until(check, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(.01)
    return False


# --- PikPak -> Drive -------------------------------------------------------------------------

class Rclone:
    """A fake `rclone copyurl`; names in `taken` are already on Drive."""

    def __init__(self, taken=()):
        self.taken, self.calls, self.gate = set(taken), [], threading.Event()
        self.gate.set()

    def __call__(self, argv, **_kw):
        self.calls.append(argv)
        outer, name = self, argv[3].rsplit('/', 1)[-1]

        class Proc:
            returncode = None
            stderr = io.StringIO('Failed to copyurl: CopyURL failed: file already exist\n'
                                 if name in outer.taken else 'Transferred: 100%\n')

            def wait(self, timeout=None):
                outer.gate.wait(5)
                self.returncode = 1 if name in outer.taken else 0

            def terminate(self):
                pass
        return Proc()


@pytest.fixture
def pull(tmp_path, monkeypatch):
    names = {}

    def make(taken=()):
        fake = Rclone(taken)
        monkeypatch.setattr(pikpak, 'get_info', lambda fid: {
            'id': fid, 'name': names[fid][0], 'kind': 'file', 'size': 10, 'mime': names[fid][1]})
        monkeypatch.setattr(pikpak, 'run_cli', lambda *a, **k: 'https://dl.example/x\n')
        monkeypatch.setattr(pikpak.subprocess, 'Popen', fake)
        monkeypatch.setattr(converter, 'gdrive_remote', lambda: 'gdrive')
        monkeypatch.setattr(converter, 'rclone_bin', lambda: 'rclone')
        history, alerts = HistoryLog(tmp_path / 'state'), Alerts()
        runner = pikpak.PikPakPullRunner(tmp_path / 'dl', None, history=history, notifier=alerts)
        return runner, fake, history, alerts
    return make, names


def test_pikpak_image_goes_to_drive_in_its_own_folder(pull):
    make, names = pull
    runner, fake, history, _ = make()
    names['a'] = ('001.JPG', 'image/jpeg')
    runner.enqueue('a', direct_gdrive=True, folder='Pack/Set 1', export_folder='converted')
    assert _until(history.count)
    assert fake.calls[0][3] == 'gdrive:converted/Pack/Set 1/001.JPG'
    assert '--no-clobber' in fake.calls[0]
    row = history.list()[0]
    assert (row['status'], row['name']) == ('completed', '001.JPG')


@pytest.mark.parametrize('name, mime, ok', [
    ('a.png', '', True), ('a.heic', 'application/octet-stream', True), ('a.webp', 'image/webp', True),
    ('x' * 250 + '.jpg', 'image/jpeg', True),
    ('a.zip', 'application/zip', False), ('a.txt', 'text/plain', False),
])
def test_which_pikpak_files_are_accepted(pull, name, mime, ok):
    make, names = pull
    runner, fake, history, _ = make()
    names['f'] = (name, mime)
    if not ok:
        with pytest.raises(ValueError, match='not a video, audio or image'):
            runner.enqueue('f', direct_gdrive=True)
        return
    runner.enqueue('f', direct_gdrive=True)
    assert _until(history.count)
    assert fake.calls[0][3].endswith(os.path.splitext(name)[1])


@pytest.mark.parametrize('folder', ['../x', 'a/../../b', '..'])
def test_folder_cannot_climb_out(pull, folder):
    make, names = pull
    runner, _, _, _ = make()
    names['a'] = ('1.jpg', 'image/jpeg')
    with pytest.raises(ValueError):
        runner.enqueue('a', direct_gdrive=True, folder=folder)


def test_a_set_gives_one_row_and_one_alert_and_names_the_failure(pull, monkeypatch):
    monkeypatch.setattr(converter, 'drive_sizes', lambda target: {'2.jpg': {99}})
    make, names = pull
    runner, fake, history, alerts = make(taken={'2.jpg'})
    fake.gate.clear()
    for i in range(1, 6):
        names[str(i)] = (f'{i}.jpg', 'image/jpeg')
        runner.enqueue(str(i), direct_gdrive=True, folder='Set')
    names['v'] = ('Clip.mkv', 'video/x-matroska')
    runner.enqueue('v', direct_gdrive=True)
    fake.gate.set()
    assert _until(lambda: history.count() == 2)
    video, images = history.list()
    assert video['name'] == 'Clip.mkv'
    assert images['status'] == 'failed' and images['name'] == '1.jpg and 4 more' and images['size'] == 40
    assert images['detail'].startswith('4 images → gdrive:converted/Set · 1 failed (2.jpg: A file with this name')
    assert _until(lambda: len(alerts.sent) == 2)


def test_a_pulled_image_skips_the_video_steps(pull, tmp_path, monkeypatch):
    make, names = pull
    runner, _, history, _ = make()
    names['a'] = ('1.jpg', 'image/jpeg')

    class Cli:
        returncode = 0

        def __init__(self, argv, **_kw):
            with open(argv[-1], 'wb') as fh:
                fh.write(b'jpg')

        def poll(self):
            return 0
    monkeypatch.setattr(pikpak.subprocess, 'Popen', Cli)
    sent = []
    runner._export_runner = type('E', (), {'enqueue': lambda self, *a, **k: sent.append((a, k))})()
    runner._convert_runner = runner._enhance_runner = runner._subtitle_runner = object()  # must stay unused
    runner.enqueue('a', folder='Set', subtitle_mode='ja', convert_preset='mp4_smart',
                   enhance_preset='demosaic_hq', export_dest='gdrive')
    assert _until(history.count)
    assert (tmp_path / 'dl/Set/1.jpg').read_bytes() == b'jpg'
    assert sent[0][0] == ('Set/1.jpg', 'gdrive') and history.list()[0]['status'] == 'completed'


# --- Files tab -> Drive ----------------------------------------------------------------------

@pytest.fixture
def export(tmp_path, monkeypatch):
    """The real upload function with a stand-in rclone that never replaces a different file."""
    drive, tool, root = tmp_path / 'drive', tmp_path / 'rclone', tmp_path / 'dl'
    (root / 'Set').mkdir(parents=True)
    drive.mkdir()
    lister = tmp_path / 'ls.py'
    lister.write_text('import json, os, sys\n'
                      'print(json.dumps([{"Name": e.name, "Size": e.stat().st_size} for e in os.scandir(sys.argv[1])]))')
    tool.write_text(f'''#!/bin/sh
[ "$1" = lsjson ] && exec "{sys.executable}" "{lister}" "{drive}/${{2#gdrive:}}"
[ "$1" = copy ] || exit 9
read -r name
dst="{drive}/${{3#gdrive:}}"
mkdir -p "$dst"
if [ -f "$dst/$name" ] && ! cmp -s "$2/$name" "$dst/$name"; then
  echo "ERROR : immutable file modified" >&2; exit 6
fi
cp "$2/$name" "$dst/$name"
''')
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(converter, 'rclone_bin', lambda: str(tool))
    monkeypatch.setattr(converter, 'gdrive_remote', lambda: 'gdrive')
    monkeypatch.setattr(converter, 'gdrive_available', lambda **_k: True)
    monkeypatch.setattr(converter, 'default_cloud_folder', lambda kind='gdrive': 'converted')
    history, alerts = HistoryLog(tmp_path / 'state'), Alerts()
    return converter.CloudExportRunner(root, history=history, notifier=alerts), root, drive, history, alerts


def test_server_images_keep_their_folder(export):
    runner, root, drive, history, alerts = export
    runner.pause()
    for name in ('ภาพ [1].png', '2.gif', '3.jpg'):
        (root / 'Set' / name).write_bytes(name.encode())
        runner.enqueue(f'Set/{name}', 'gdrive')
    runner.resume()
    assert _until(history.count)
    assert sorted(p.name for p in (drive / 'converted/Set').iterdir()) == ['2.gif', '3.jpg', 'ภาพ [1].png']
    row = history.list()[0]
    assert (row['status'], row['name']) == ('completed', 'ภาพ [1].png and 2 more')
    assert row['detail'] == '3 images → GDrive:converted/Set'
    assert _until(lambda: len(alerts.sent) == 1) and history.count() == 1


def test_another_picture_with_that_name_is_not_replaced_nor_deleted(export):
    runner, root, drive, history, _ = export
    (drive / 'converted/Set').mkdir(parents=True)
    (drive / 'converted/Set/1.jpg').write_bytes(b'old')
    (root / 'Set/1.jpg').write_bytes(b'new')
    runner.enqueue('Set/1.jpg', 'gdrive', delete_after_export=True)
    assert _until(history.count)
    assert 'was not replaced' in history.list()[0]['detail']
    assert (drive / 'converted/Set/1.jpg').read_bytes() == b'old'
    assert (root / 'Set/1.jpg').read_bytes() == b'new'


def test_other_file_types_are_still_refused(export):
    runner, root, _, _, _ = export
    (root / 'Set/a.zip').write_bytes(b'z')
    with pytest.raises(ValueError, match='Only video, image or subtitle'):
        runner.enqueue('Set/a.zip', 'gdrive')


# --- reporting -------------------------------------------------------------------------------

def test_batch_splits_by_folder_and_reports_a_cancel_without_an_alert(tmp_path):
    history, alerts = HistoryLog(tmp_path), Alerts()
    batch = PhotoBatch('export', alerts, history)
    batch.flush()
    batch.sent('A', '1.jpg', 5)
    batch.sent('B', '1.jpg', 5)
    batch.cancelled('B', '2.jpg')
    batch.flush()
    batch.flush()
    assert [(r['status'], r['detail']) for r in history.list()] == [
        ('cancelled', '1 image → B · cancelled by user'), ('completed', '1 image → A')]
    assert len(alerts.sent) == 1
