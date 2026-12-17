import json
import os

import pytest

from uav_downloader.web.library_tags import LibraryTags, clean_tag


def _payload(*paths):
    return {'videos': [{'path': p} for p in paths]}


def test_add_remove_case_insensitive_and_persist(tmp_path):
    t = LibraryTags(tmp_path)
    t.update(['A/x.mp4', 'b.mp4'], add=['Fav', ' to  sub '])
    out = t.update(['b.mp4'], add=['fav', 'Later'], remove=['TO SUB'])
    assert out == {'tags': {'b.mp4': ['Fav', 'Later']}}            # existing spelling reused
    p = _payload('A/x.mp4', 'b.mp4', 'c.mp4')
    LibraryTags(tmp_path).attach(p)                                   # reload from disk
    assert [v['tags'] for v in p['videos']] == [['Fav', 'to sub'], ['Fav', 'Later'], []]
    assert p['all_tags'] == [{'tag': 'Fav', 'count': 2}, {'tag': 'Later', 'count': 1},
                             {'tag': 'to sub', 'count': 1}]
    t.update(['b.mp4'], remove=['fav', 'later'])
    assert 'b.mp4' not in json.loads((tmp_path / 'library_tags.json').read_text())['tags']
    if os.name == 'posix':
        assert (tmp_path / 'library_tags.json').stat().st_mode & 0o777 == 0o600


def test_attach_prunes_missing_but_not_on_empty_scan(tmp_path):
    t = LibraryTags(tmp_path)
    t.update(['gone.mp4', 'kept.mp4'], add=['x'])
    t.attach({'videos': []})                                          # failed/empty scan keeps tags
    assert set(json.loads((tmp_path / 'library_tags.json').read_text())['tags']) == {'gone.mp4', 'kept.mp4'}
    t.attach(_payload('kept.mp4'))
    assert set(json.loads((tmp_path / 'library_tags.json').read_text())['tags']) == {'kept.mp4'}


def test_validation(tmp_path):
    t = LibraryTags(tmp_path)
    assert clean_tag('ｆａｖ') == 'fav'
    for bad in ('', '   ', 'a,b', 'x' * 25, 5, 'a\tb'.replace('\t', '\x01')):
        with pytest.raises(ValueError):
            clean_tag(bad)
    with pytest.raises(ValueError):
        t.update(['a.mp4'])                                           # nothing to do
    with pytest.raises(ValueError):
        t.update([], add=['x'])
    t.update(['a.mp4'], add=[f't{i}' for i in range(20)])
    with pytest.raises(ValueError):
        t.update(['a.mp4'], add=['one-more'])
    p = _payload('a.mp4')
    t.attach(p)
    assert len(p['videos'][0]['tags']) == 20                          # rejected call changed nothing


def test_http_route(tmp_path):
    import base64
    import threading
    import urllib.request
    from uav_downloader.web.queue import QueueManager
    from uav_downloader.web.server import make_server

    dl = tmp_path / 'dl'
    (dl / 'F').mkdir(parents=True)
    (dl / 'F' / 'v.mp4').write_bytes(b'0' * 10)
    (dl / 'note.txt').write_text('x')
    q = QueueManager(dl, tmp_path / 'st', runner=lambda *a: True, autostart=False, retry_delays=())
    token = 'uav-test-token-0123456789abcdefghijklmnop'
    srv = make_server('127.0.0.1', 0, token, q)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    def call(path, body=None):
        req = urllib.request.Request(f'http://127.0.0.1:{port}{path}',
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
                                              'Host': f'127.0.0.1:{port}'})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    try:
        st, out = call('/api/library/tags', {'paths': ['F/v.mp4'], 'add': ['Fav']})
        assert st == 200 and out['tags'] == {'F/v.mp4': ['Fav']}
        st, lib = call('/api/library')
        v = [x for x in lib['videos'] if x['path'] == 'F/v.mp4'][0]
        assert v['tags'] == ['Fav'] and lib['all_tags'] == [{'tag': 'Fav', 'count': 1}]
        for body in ({'paths': ['note.txt'], 'add': ['x']}, {'paths': ['../x.mp4'], 'add': ['x']},
                     {'paths': ['F/v.mp4'], 'add': ['x'], 'extra': 1}, {'paths': 'F/v.mp4', 'add': ['x']}):
            assert call('/api/library/tags', body)[0] == 400
    finally:
        srv.shutdown()
        q.close()
