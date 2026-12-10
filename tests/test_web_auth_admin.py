import base64
import http.client
import json
import os
import stat
import threading
from urllib.parse import urlsplit

import pytest

from uav_downloader.web.queue import QueueManager
from uav_downloader.web.server import make_server


def _basic(user: str, pwd: str) -> str:
    return 'Basic ' + base64.b64encode(f'{user}:{pwd}'.encode('utf-8')).decode('ascii')


def _req(base, path, body=None, **headers):
    parsed = urlsplit(base)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=5)
    try:
        hdrs = {'Host': parsed.netloc, **headers}
        if body is None:
            conn.request('GET', path, headers=hdrs)
        else:
            raw = json.dumps(body).encode('utf-8')
            hdrs.setdefault('Content-Type', 'application/json')
            hdrs['Content-Length'] = str(len(raw))
            conn.request('POST', path, body=raw, headers=hdrs)
        resp = conn.getresponse()
        return resp.status, dict(resp.getheaders()), resp.read()
    finally:
        conn.close()


@pytest.fixture
def admin_web(tmp_path, monkeypatch):
    monkeypatch.delenv('UAV_WEB_USER', raising=False)
    monkeypatch.delenv('UAV_WEB_PASSWORD', raising=False)
    monkeypatch.delenv('UAV_123AV_PROXY', raising=False)
    monkeypatch.delenv('UAV_SUPJAV_PROXY', raising=False)
    monkeypatch.delenv('UAV_MISSAV_SKIP_DEAD', raising=False)
    dl = tmp_path / 'downloads'
    st = tmp_path / 'state'
    dl.mkdir()
    q = QueueManager(dl, st, runner=lambda *a: True, autostart=False)
    srv = make_server('127.0.0.1', 0, None, q, username='admin', password='InitialPassword123')
    thread = threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{srv.server_port}', st
    finally:
        srv.shutdown()
        srv.server_close()
        q.close()


def test_basic_auth_and_www_authenticate_header(admin_web):
    base, _st = admin_web
    # External client (no X-Requested-With) gets WWW-Authenticate: Basic
    code, hdrs, _ = _req(base, '/api/admin/info')
    assert code == 401
    assert any(k.lower() == 'www-authenticate' and 'Basic' in v for k, v in hdrs.items())

    # Fetch client (X-Requested-With: fetch) omits WWW-Authenticate so browser dialog never pops up
    code, hdrs, _ = _req(base, '/api/admin/info', **{'X-Requested-With': 'fetch'})
    assert code == 401
    assert not any(k.lower() == 'www-authenticate' for k in hdrs)

    # Wrong password rejected
    code, _, _ = _req(base, '/api/admin/info', Authorization=_basic('admin', 'WrongPass999'))
    assert code == 401

    # Valid Basic Auth succeeds
    code, _, raw = _req(base, '/api/admin/info', Authorization=_basic('admin', 'InitialPassword123'))
    assert code == 200
    data = json.loads(raw)
    assert data['username'] == 'admin'
    assert data['auth_mode'] == 'basic'
    assert data['has_custom_credentials'] is False
    assert 'password' not in raw.decode('utf-8').lower()


def test_admin_credentials_update_and_persistence(admin_web):
    base, st = admin_web
    old_auth = {'Authorization': _basic('admin', 'InitialPassword123')}

    # Wrong current password -> 400
    code, _, _ = _req(base, '/api/admin/credentials', {
        'current_password': 'WrongPassword',
        'new_username': 'boss',
        'new_password': 'NewStrongPassword99',
    }, **old_auth)
    assert code == 400

    # Valid update -> 200, writes chmod 600 state/auth.json
    code, _, raw = _req(base, '/api/admin/credentials', {
        'current_password': 'InitialPassword123',
        'new_username': 'boss',
        'new_password': 'NewStrongPassword99',
    }, **old_auth)
    assert code == 200
    res = json.loads(raw)
    assert res['username'] == 'boss'
    assert res['has_custom_credentials'] is True

    auth_file = st / 'auth.json'
    assert auth_file.is_file()
    assert stat.S_IMODE(auth_file.stat().st_mode) == 0o600
    stored = json.loads(auth_file.read_text(encoding='utf-8'))
    assert stored['username'] == 'boss'
    assert stored['password_hash'].startswith('pbkdf2_sha256$')
    assert 'NewStrongPassword99' not in auth_file.read_text(encoding='utf-8')

    # Old credentials now fail; new credentials succeed
    assert _req(base, '/api/queue', **old_auth)[0] == 401
    assert _req(base, '/api/queue', Authorization=_basic('boss', 'NewStrongPassword99'))[0] == 200


def test_admin_runtime_settings_update(admin_web):
    base, st = admin_web
    auth = {'Authorization': _basic('admin', 'InitialPassword123')}

    # Invalid proxy scheme rejected
    assert _req(base, '/api/admin/runtime', {'proxy_123av': 'ftp://bad'}, **auth)[0] == 400

    code, _, raw = _req(base, '/api/admin/runtime', {
        'proxy_123av': 'socks5h://127.0.0.1:40000',
        'proxy_supjav': '',
        'disk_warn_gb': 20,
        'disk_warn_pct': 90,
        'missav_skip_dead': True,
    }, **auth)
    assert code == 200
    settings = json.loads(raw)['settings']
    assert settings['proxy_123av'] == 'socks5h://127.0.0.1:40000'
    assert settings['disk_warn_gb'] == 20
    assert settings['disk_warn_pct'] == 90
    assert settings['missav_skip_dead'] is True
    assert os.environ.get('UAV_123AV_PROXY') == 'socks5h://127.0.0.1:40000'
    assert stat.S_IMODE((st / 'admin_settings.json').stat().st_mode) == 0o600
