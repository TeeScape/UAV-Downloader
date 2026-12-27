"""Drive folders addressed by ID, files that are there already, and what a failure means."""
import io
import json
import time
from types import SimpleNamespace

import pytest

from uav_downloader.web import converter, drive_target, pikpak, routes_library
from uav_downloader.web.cloud_index import CloudIndex
from uav_downloader.web.history import HistoryLog
from uav_downloader.web.task_store import TaskStore

ID = '1AbcDEF_ghi-JKL234'
T = '{%s}/Movies/Program' % ID


@pytest.fixture(autouse=True)
def drive(monkeypatch):
    monkeypatch.setattr(converter, 'gdrive_available', lambda **_k: True)
    monkeypatch.setattr(converter, 'gdrive_remote', lambda: 'gdrive')
    monkeypatch.setattr(converter, 'rclone_bin', lambda: 'rclone')
    monkeypatch.setattr(converter, 'default_cloud_folder', lambda kind='gdrive': 'converted')


def _until(check, timeout=8):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(.01)
    return False


# --- targets ---------------------------------------------------------------------------------

@pytest.mark.parametrize('target, shown, args', [
    ('', [], ['gdrive:']),
    ('/', [], ['gdrive:']),
    ('/A/B', ['A', 'B'], ['gdrive:A/B']),
    (T, ['Movies', 'Program'], ['gdrive:', '--drive-root-folder-id', ID]),
    (T + '//New/Set: 1', ['Movies', 'Program', 'New', 'Set: 1'], ['gdrive:New/Set: 1', '--drive-root-folder-id', ID]),
    ('{short}/A', ['{short}', 'A'], ['gdrive:{short}/A']),
])
def test_targets(target, shown, args):
    assert drive_target.drive_parts(target) == shown
    assert drive_target.drive_args('gdrive', target) == args


def test_joining_stays_below_the_chosen_folder():
    join = drive_target.drive_join
    assert join('/A', 'B', '', 'c.mp4') == 'A/B/c.mp4'
    assert join(T) == T and join(T, 'x') == T + '//x'
    assert join(join(T, 'New/Set'), 'c.mp4') == T + '//New/Set/c.mp4'


@pytest.mark.parametrize('bad', [T + '//../x', '{%s}/../x' % ID, T + '//a\nb'])
def test_an_id_does_not_let_a_bad_path_through(bad):
    with pytest.raises(ValueError, match='Invalid Google Drive folder'):
        drive_target.drive_args('gdrive', bad)


# --- listing ---------------------------------------------------------------------------------

def _run(monkeypatch, rows=(), code=0, err=''):
    calls = []

    def run(argv, **_kw):
        calls.append(argv)
        return SimpleNamespace(returncode=code, stdout=json.dumps(list(rows)).encode(), stderr=err.encode())
    monkeypatch.setattr(converter.subprocess, 'run', run)
    return calls


def test_two_folders_with_one_name_stay_apart(monkeypatch):
    calls = _run(monkeypatch, [{'Name': 'Program', 'ID': 'new', 'ModTime': '2026-09-23T02:04:15.947Z'},
                               {'Name': 'Program', 'ID': 'old', 'ModTime': '2019-11-29T08:19:39.006Z'}])
    out = converter.list_drive_folders(T)
    assert out['parts'] == ['Movies', 'Program']
    assert [(f['id'], f['modified']) for f in out['folders']] == [('old', '2019-11-29'), ('new', '2026-09-23')]
    assert calls[0][1:5] == ['lsjson', 'gdrive:', '--drive-root-folder-id', ID]


def test_a_missing_folder_is_new_only_below_the_chosen_one(monkeypatch):
    _run(monkeypatch, code=3, err='directory not found')
    assert converter.list_drive_folders(T + '//New')['exists'] is False
    with pytest.raises(ValueError, match='no longer there'):
        converter.list_drive_folders(T)
    _run(monkeypatch, code=1, err="ERROR : : error listing: couldn't list directory: googleapi: Error 404: File not found: ., notFound")
    with pytest.raises(ValueError, match='no longer there'):
        converter.list_drive_folders(T)


# --- reasons ---------------------------------------------------------------------------------

@pytest.mark.parametrize('line, meaning', [
    ('2026/12/27 10:00:00 CRITICAL: empty token found - please run "rclone config reconnect gdrive:"', 'no longer connected'),
    ('googleapi: Error 403: User Rate Limit Exceeded., userRateLimitExceeded', 'limiting requests'),
    ("Error 403: Quota exceeded for quota metric 'Queries' and limit 'Queries per minute'", 'limiting requests'),
    ('googleapi: Error 403: The user has exceeded their Drive storage quota, storageQuotaExceeded', 'is full'),
    ('googleapi: Error 404: File not found: abc., notFound', 'no longer there'),
])
def test_known_failures_are_explained(line, meaning):
    text = drive_target.drive_reason(['first', line], 1)
    assert meaning in text and text.endswith(f'({line})')


def test_unknown_failures_and_chatter_are_left_alone():
    assert drive_target.drive_reason(['boom'], 1) == 'boom'
    assert drive_target.drive_reason([], 7) == 'exit code 7'
    assert drive_target.drive_hint(['2026/12/27 10:00:00 NOTICE: Config file not found: token expired']) == ''


# --- PikPak -> Drive --------------------------------------------------------------------------

@pytest.fixture
def pull(tmp_path, monkeypatch):
    env = SimpleNamespace(calls=[], text='', code=0, there={}, listed=[], alerts=[], uploaded=[], history=HistoryLog(tmp_path / 'state'))

    class Proc:
        returncode = None

        def __init__(self, argv, **_kw):
            env.calls.append(argv)
            self.stderr = io.StringIO(env.text)

        def wait(self, timeout=None):
            self.returncode = env.code

    def sizes(target):
        env.listed.append(target)
        if isinstance(env.there, Exception):
            raise env.there
        return env.there.get(target)
    files = {'v': 'v.mp4', 'p': 'p.jpg'}
    monkeypatch.setattr(converter, 'drive_sizes', sizes)
    monkeypatch.setattr(pikpak, 'get_info', lambda i: {'id': i, 'name': files.get(i, 'Top'), 'kind': 'file' if i in files else 'folder', 'size': 9, 'mime': ''})
    monkeypatch.setattr(pikpak, 'list_folder', lambda i, token='': {'next': '', 'items': [
        {'id': 'v', 'name': 'v.mp4', 'kind': 'file', 'size': 9, 'mime': ''}, {'id': 'p', 'name': 'p.jpg', 'kind': 'file', 'size': 9, 'mime': ''},
        {'id': 'sub', 'name': 'Sub', 'kind': 'folder', 'size': 0, 'mime': ''}] if i == 'top' else [
        {'id': 'w', 'name': 'w.mp4', 'kind': 'file', 'size': 9, 'mime': ''}]})
    monkeypatch.setattr(pikpak, 'run_cli', lambda *a, **k: 'https://dl.example/x\n')
    monkeypatch.setattr(pikpak.subprocess, 'Popen', Proc)
    env.runner = pikpak.PikPakPullRunner(tmp_path / 'dl', None, history=env.history,
                                         notifier=SimpleNamespace(notify=lambda *a: env.alerts.append(a)))
    env.runner.on_uploaded = env.uploaded.append
    env.idle = lambda: _until(lambda: env.runner._worker_thread is None)
    return env


def test_a_copy_goes_to_the_folder_with_that_id(pull):
    pull.runner.enqueue('v', direct_gdrive=True, export_folder=T, folder='Set 1')
    assert pull.idle()
    assert pull.calls[0][3:6] == ['gdrive:Set 1/v.mp4', '--drive-root-folder-id', ID]
    assert pull.uploaded == [T + '//Set 1/v.mp4']
    assert pull.history.list()[0]['detail'] == 'PikPak → gdrive:Movies/Program/Set 1/v.mp4'  # names, not the ID


def test_a_file_sent_before_is_not_a_failure(pull):
    pull.text, pull.code, pull.there = 'CopyURL failed: file already exist\n', 1, {T: {'v.mp4': {9}, 'p.jpg': {9}}}
    pull.runner.enqueue('v', direct_gdrive=True, export_folder=T)
    assert pull.idle()
    row = pull.history.list()[0]
    assert row['status'] == 'completed' and row['detail'].startswith('Already on Google Drive: ') and pull.uploaded == [T + '//v.mp4']
    pull.runner.enqueue('p', direct_gdrive=True, export_folder=T)
    assert pull.idle()
    row = pull.history.list()[0]
    assert (row['status'], row['detail']) == ('completed', '0 images → gdrive:Movies/Program · 1 already there') and pull.alerts == []


def test_a_name_that_cannot_be_checked_is_still_a_failure(pull):
    pull.text, pull.code, pull.there = 'CopyURL failed: file already exist\n', 1, ValueError('offline')
    pull.runner.enqueue('v', direct_gdrive=True)
    assert pull.idle() and 'was not replaced' in pull.runner.snapshot()['error']


def test_sending_a_folder_again_sends_only_what_is_new(pull):
    pull.there = {T + '//Top': {'v.mp4': {9}, 'p.jpg': {8}}}  # p.jpg: same name, another size
    pull.runner.enqueue_folder('top', folder='Top', export_folder=T)
    assert pull.idle()
    assert [c[3] for c in pull.calls] == ['gdrive:Top/p.jpg', 'gdrive:Top/Sub/w.mp4']
    row = next(r for r in pull.history.list() if r['name'] == 'Top')
    assert row['detail'] == 'Folder → Google Drive: 2 files queued · 1 already there'
    assert T + '//Top/v.mp4' in pull.uploaded


def test_a_folder_that_is_all_there_sends_nothing(pull):
    pull.there = {'Mine': {'v.mp4': {9}, 'p.jpg': {9}}, 'Mine/Sub': {'w.mp4': {9}}}
    pull.runner.enqueue_folder('top', export_folder='/Mine')
    assert pull.idle() and pull.calls == [] and pull.runner.snapshot()['already'] == 3
    assert pull.history.list()[0]['status'] == 'completed' and pull.alerts == []


@pytest.mark.parametrize('there, listings', [({}, 1), (ValueError('offline'), 1)])
def test_a_new_or_unreadable_destination_gets_everything(pull, there, listings):
    pull.there = there
    pull.runner.enqueue_folder('top', export_folder='/Mine')
    assert pull.idle() and len(pull.calls) == 3 and len(pull.listed) == listings


# --- files on the server -> Drive -------------------------------------------------------------

@pytest.fixture
def export(tmp_path, monkeypatch):
    root = tmp_path / 'dl'
    (root / 'Star').mkdir(parents=True)
    (root / 'Star/a.mp4').write_bytes(b'12345')
    (root / 'Star/a.srt').write_bytes(b's')
    env = SimpleNamespace(root=root, sent=[], uploaded=[], taken=set(), sizes={}, pikpak=[])

    def upload(src, folder, on_pct=None, on_proc=None, *, keep_existing=False):
        env.sent.append((src.name, folder, keep_existing))
        if keep_existing and src.name in env.taken:
            raise drive_target.DriveFileExists
    monkeypatch.setattr(converter, '_upload_file_to_gdrive', upload)
    monkeypatch.setattr(converter, 'drive_sizes', lambda target: env.sizes)
    monkeypatch.setattr(converter, 'ensure_pikpak_folder', lambda path: env.pikpak.append(path) or 'x')
    monkeypatch.setattr(converter, '_upload_file_to_pikpak', lambda *a, **k: None)
    monkeypatch.setattr(pikpak, 'available', lambda: True)
    env.store = TaskStore(tmp_path / 'state')
    env.runner = converter.CloudExportRunner(root, task_store=env.store)
    env.runner.on_uploaded = env.uploaded.append
    env.done = lambda: _until(lambda: env.runner._worker_thread is None)
    return env


def _post(env, **data):
    out = []
    routes_library.POST_ROUTES['/api/library/export'](
        SimpleNamespace(_send=lambda *a: out.append(a)), {'path': 'Star/a.mp4', 'dest': 'gdrive', **data}, SimpleNamespace(export_runner=env.runner))
    return out


@pytest.mark.parametrize('data, folder', [
    ({}, 'converted/Star'), ({'remote_folder': T}, T + '//Star'), ({'remote_folder': T, 'flat': True}, T),
    ({'remote_folder': '/', 'flat': True}, ''),
])
def test_library_files_go_to_the_picked_folder(export, data, folder):
    _post(export, **data)
    assert export.done() and export.runner.snapshot()['status'] == 'completed'
    picked = bool(data)
    assert export.sent == [('a.mp4', folder, picked), ('a.srt', folder, False)]
    assert export.uploaded == [drive_target.drive_join(folder, 'a.mp4')]


def test_a_folder_picked_on_drive_is_not_used_on_pikpak(export):
    _post(export, dest='both', remote_folder=T)
    assert export.done() and export.pikpak == ['converted/Star'] and export.sent[0][1] == T + '//Star'


@pytest.mark.parametrize('size, clean, status, names', [
    (5, False, 'completed', ['a.mp4', 'a.srt']),  # the same video: its subtitles still go
    (6, False, 'failed', ['a.mp4']),
    (5, True, 'failed', ['a.mp4']),  # not proven enough to delete the local file
])
def test_a_video_in_a_picked_folder_is_not_replaced(export, size, clean, status, names):
    export.taken, export.sizes = {'a.mp4'}, {'a.mp4': {size}}
    _post(export, remote_folder=T, delete_after_export=clean)
    assert export.done() and export.runner.snapshot()['status'] == status
    assert [s[0] for s in export.sent] == names and (export.root / 'Star/a.mp4').exists()


def test_the_choice_survives_a_restart_and_a_bad_folder_is_refused(export):
    export.runner.pause()
    _post(export, remote_folder=T, flat=True)
    saved = export.store.snapshot()['export'][0]
    assert (saved['remote_folder'], saved['picked'], saved['flat']) == (T, True, True)
    old = {k: v for k, v in saved.items() if k not in {'picked', 'flat'}}  # saved by the version before
    export.runner._restore_item(old)
    with pytest.raises(ValueError, match='Invalid Google Drive folder'):
        _post(export, remote_folder='../x')


# --- "already on Drive" warning ----------------------------------------------------------------

def test_the_index_follows_the_id(tmp_path):
    calls = []

    def run(argv, **_kw):
        calls.append(argv)
        if ID in argv:
            return SimpleNamespace(returncode=0, stdout=b'SSIS-001.mp4\n', stderr=b'')
        if 'goneFolder1' in argv:
            return SimpleNamespace(returncode=1, stdout=b'', stderr=b'googleapi: Error 404: File not found: ., notFound')
        return SimpleNamespace(returncode=0, stdout=b'', stderr=b'')
    index = CloudIndex(tmp_path, run=run, autostart=False)
    index.add(T + '//SSIS-001.mp4')
    index.add('{goneFolder1}/X//ABW-297.mp4')
    assert index.find('https://missav.ws/en/ssis-001') == 'Movies/Program/SSIS-001.mp4'
    assert index.refresh()
    assert index.find('https://missav.ws/en/ssis-001') == 'Movies/Program/SSIS-001.mp4'
    assert index.find('https://missav.ws/en/abw-297') == ''
