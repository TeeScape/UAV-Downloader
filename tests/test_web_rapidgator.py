import io
import os
import stat
import threading
from urllib.parse import parse_qs, urlsplit

import pytest

from uav_downloader.web import rapidgator as rg
from uav_downloader.web.queue import validate_job

FID = '821ca3719d9a371b9aa8050693416086'
URL = f'https://rapidgator.net/file/{FID}'
BODY = b'x' * (3 * 1024 * 1024 + 123)


class FakeAPI:
    def __init__(self, premium=True):
        self.premium = premium
        self.calls = []
        self.expire_once = False

    def __call__(self, url):
        parts = urlsplit(url)
        method = parts.path.split('/api/v2/')[1]
        q = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.calls.append(method)
        if method == 'user/login':
            if q['password'] != 'pw':
                return {'status': 401, 'details': 'Wrong login or password'}
            return {'status': 200, 'response': {'token': 'tok', 'user': {
                'is_premium': self.premium, 'traffic': {'left': 5 * 2**30}, 'premium_end_time': 1800000000}}}
        if self.expire_once:
            self.expire_once = False
            return {'status': 401, 'details': 'Session expired'}
        assert q['token'] == 'tok'
        if method == 'file/info':
            return {'status': 200, 'response': {'file': {'name': 'My Video.mp4', 'size': len(BODY)}}}
        if method == 'file/download':
            return {'status': 200, 'response': {'download_url': 'https://cdn.example/dl'}}
        return {'status': 404}


class Resp(io.BytesIO):
    def __init__(self, data, status):
        super().__init__(data)
        self.status = status
        self.headers = {'Content-Length': str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def opener(url, start):
    return Resp(BODY[start:], 206 if start else 200)


def test_url_parsing_and_queue_validation():
    assert rg.file_id_from_url(URL) == FID
    assert rg.file_id_from_url(URL + '/name.mp4.html') == FID
    assert rg.file_id_from_url(f'https://rg.to/file/{FID}') == FID
    for bad in (f'http://rapidgator.net/file/{FID}', f'https://rapidgator.net/file/{FID}?x=1',
                'https://rapidgator.net/file/zzz', f'https://evil.com/file/{FID}'):
        assert rg.file_id_from_url(bad) is None
    assert validate_job({'url': URL})['url'] == URL
    with pytest.raises(ValueError):
        validate_job({'url': 'https://evil.com/file/' + FID})


def test_credentials_stored_private_and_masked(tmp_path):
    api = FakeAPI()
    store = rg.RapidgatorStore(tmp_path, http_json=api)
    st = store.update({'login': 'someone@mail.com', 'password': 'pw'})
    assert st['configured'] and st['is_premium'] and 'pw' not in str(st) and 'someone' not in st['login_masked']
    if os.name != 'nt':
        assert stat.S_IMODE((tmp_path / 'rapidgator.json').stat().st_mode) == 0o600
    with pytest.raises(rg.RapidgatorError):
        store.update({'login': 'someone@mail.com', 'password': 'bad'})
    assert 'Login failed' in store.status()['last_error']


def test_non_premium_refused(tmp_path):
    store = rg.RapidgatorStore(tmp_path, http_json=FakeAPI(premium=False))
    with pytest.raises(rg.RapidgatorError, match='not premium'):
        store.update({'login': 'a@b.c', 'password': 'pw'})


def test_download_resume_and_token_refresh(tmp_path):
    api = FakeAPI()
    store = rg.RapidgatorStore(tmp_path / 'st', http_json=api)
    store.update({'login': 'a@b.c', 'password': 'pw'})
    root = tmp_path / 'dl'
    (root / 'Rapidgator').mkdir(parents=True)
    (root / 'Rapidgator' / f'.{FID}.My Video.mp4.part').write_bytes(BODY[:1000])   # partial from earlier run
    api.expire_once = True
    events = []
    job = {'url': URL, 'speed_limit_mib': 0}
    ok = rg.run_download(job, root, threading.Event(), lambda *a: events.append(a), store=store, opener=opener)
    assert ok
    out = root / 'Rapidgator' / 'My Video.mp4'
    assert out.read_bytes() == BODY and not (root / 'Rapidgator' / f'.{FID}.My Video.mp4.part').exists()
    assert ('Rapidgator/My Video.mp4' in [e[3][7:] for e in events if str(e[3]).startswith('output:')])
    assert api.calls.count('user/login') == 2       # initial + refresh after 401
    assert job['_rg_output'] == str(out)


def test_cancel_keeps_part(tmp_path):
    api = FakeAPI()
    store = rg.RapidgatorStore(tmp_path / 'st', http_json=api)
    store.update({'login': 'a@b.c', 'password': 'pw'})
    cancel = threading.Event(); cancel.set()
    assert rg.run_download({'url': URL}, tmp_path / 'dl', cancel, lambda *a: None, store=store, opener=opener) is False


def test_safe_filename():
    name = rg.safe_filename('../../etc/passwd', 'x')
    assert '/' not in name and '..' not in name and name.endswith('etc_passwd')
    assert rg.safe_filename('', 'fid') == 'fid'


def test_same_name_partial_of_other_file_is_not_spliced(tmp_path):
    api = FakeAPI()
    store = rg.RapidgatorStore(tmp_path / 'st', http_json=api)
    store.update({'login': 'a@b.c', 'password': 'pw'})
    root = tmp_path / 'dl'
    (root / 'Rapidgator').mkdir(parents=True)
    # A leftover partial of a different upload that had the same name.
    (root / 'Rapidgator' / 'My Video.mp4.part').write_bytes(b'X' * 1000)
    job = {'url': URL, 'speed_limit_mib': 0}
    assert rg.run_download(job, root, threading.Event(), lambda *a: None, store=store, opener=opener)
    assert (root / 'Rapidgator' / 'My Video.mp4').read_bytes() == BODY
