import json
import tarfile
from types import SimpleNamespace

from uav_downloader.web import converter, state_backup as sb


def _state(tmp_path):
    d = tmp_path / 'state'
    d.mkdir()
    (d / 'queue.json').write_text('{"jobs": []}')
    (d / 'history.jsonl').write_text('{}\n')
    (d / 'auth.json').write_text('{"hash": "x"}')
    (d / 'groq_settings.json').write_text('{"api_key": "gsk_secret"}')
    (d / 'admin_settings.json').write_text(json.dumps({'proxy_123av': 'http://u:p@h:1', 'disk_warn_gb': 15}))
    return d


def test_archive_is_allowlisted_and_scrubbed(tmp_path):
    d = _state(tmp_path)
    arc = tmp_path / 'a.tar.gz'
    names = sb.build_archive(d, arc)
    assert set(names) == {'queue.json', 'history.jsonl', 'admin_settings.json'}
    with tarfile.open(arc) as tar:
        assert not any(n in tar.getnames() for n in sb.SECRET_FILES)
        admin = json.loads(tar.extractfile('admin_settings.json').read())
    assert admin == {'proxy_123av': '', 'disk_warn_gb': 15}
    assert not set(sb.INCLUDE) & set(sb.SECRET_FILES)


class _N:
    def __init__(self):
        self.sent = []

    def notify(self, e, t, d=''):
        self.sent.append(e)


def test_run_uploads_prunes_and_alerts(tmp_path, monkeypatch):
    d = _state(tmp_path)
    calls, rc = [], {'v': 0}

    def run(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(returncode=rc['v'] if argv[1] == 'copyto' else 0, stdout=b'',
                               stderr=b'Failed to copy: token expired\n')
    monkeypatch.setattr(converter, 'gdrive_available', lambda fresh=False: True)
    monkeypatch.setattr(converter, 'gdrive_remote', lambda: 'gdrive')
    n = _N()
    bk = sb.StateBackup(d, notifier=n, run=run, clock=lambda: 1_700_000_000.0, autostart=False)
    st = bk.run()
    assert st['ok'] is True and st['remote'].startswith('gdrive:uav-state-backup/state-')
    assert [c[1] for c in calls] == ['copyto', 'delete'] and '14d' in calls[1]
    assert bk.health()[0] == 'ok'
    rc['v'] = 1
    st = bk.run()
    assert st['ok'] is False and 'token expired' in st['detail'] and n.sent == ['failed']
    bk.run()
    assert n.sent == ['failed']                      # no repeat while still failing
    assert sb.StateBackup(d, autostart=False).health()[0] == 'fail'   # persisted


def test_not_configured_is_skip(tmp_path, monkeypatch):
    monkeypatch.setattr(converter, 'gdrive_available', lambda fresh=False: False)
    bk = sb.StateBackup(_state(tmp_path), run=lambda *a, **k: 1 / 0, autostart=False)
    assert bk.run()['ok'] is None and bk.health()[0] == 'skip'


def test_folder_env_is_validated(monkeypatch):
    monkeypatch.setenv('UAV_STATE_BACKUP_FOLDER', '../etc')
    assert sb.backup_folder() == 'uav-state-backup'
    monkeypatch.setenv('UAV_STATE_BACKUP_FOLDER', 'backups/uav')
    assert sb.backup_folder() == 'backups/uav'
