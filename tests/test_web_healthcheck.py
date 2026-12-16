from uav_downloader.web.healthcheck import SubtitleHealthCheck


class _Notifier:
    def __init__(self):
        self.sent = []

    def notify(self, event, title, detail=''):
        self.sent.append((event, title))


def test_alerts_on_first_failure_and_recovery(tmp_path):
    results = {'v': [('Local Whisper', 'fail', 'TypeError: metadata_errors')]}
    n = _Notifier()
    h = SubtitleHealthCheck(tmp_path, notifier=n, checks=lambda: results['v'], autostart=False)
    st = h.run()
    assert st['ok'] is False and st['results'][0]['status'] == 'fail'
    h.run()                                     # still failing → no second alert
    assert [e for e, _ in n.sent] == ['failed']
    results['v'] = [('Local Whisper', 'ok', 'fine'), ('Groq API', 'skip', 'no key')]
    assert h.run()['ok'] is True
    assert [e for e, _ in n.sent] == ['failed', 'completed']
    h2 = SubtitleHealthCheck(tmp_path, checks=lambda: [], autostart=False)
    assert h2.status()['ok'] is True and h2.status()['next_run'] > 0


def test_run_now_refuses_when_busy(tmp_path):
    h = SubtitleHealthCheck(tmp_path, is_busy=lambda: True, checks=lambda: [], autostart=False)
    try:
        h.run_now()
        assert False
    except ValueError as exc:
        assert 'subtitle job' in str(exc)


def test_crashing_checks_are_reported(tmp_path):
    def boom():
        raise RuntimeError('x')
    st = SubtitleHealthCheck(tmp_path, checks=boom, autostart=False).run()
    assert st['ok'] is False and 'RuntimeError' in st['results'][0]['detail']


def test_translator_check():
    from types import SimpleNamespace
    from uav_downloader.web import healthcheck as hc
    st, detail = hc.check_translator(lambda: SimpleNamespace(provider='local'))
    assert st == 'fail' and 'Thai' in detail

    def raises():
        raise RuntimeError('OpenAI API key is not configured.')
    assert hc.check_translator(raises) == ('fail', 'OpenAI API key is not configured.')
    orig = hc._ping_models
    hc._ping_models = lambda base, key, label: ('ok', f'{label} key accepted')
    try:
        st, detail = hc.check_translator(lambda: SimpleNamespace(
            provider='groq', api_key='k', base_url='https://api.groq.com/openai/v1', model='llama'))
        assert st == 'ok' and 'model llama' in detail
    finally:
        hc._ping_models = orig


def test_service_checks_isolate_crashes(monkeypatch):
    from uav_downloader.web import healthcheck as hc

    def boom():
        raise RuntimeError('cli exploded')
    monkeypatch.setattr(hc, 'SERVICE_CHECKS', (('A', lambda: ('ok', 'fine')), ('B', boom)))
    rows = hc.service_checks()
    assert rows[0] == ('A', 'ok', 'fine')
    assert rows[1][0] == 'B' and rows[1][1] == 'fail' and 'RuntimeError' in rows[1][2]


def test_gdrive_check(monkeypatch):
    import json
    from types import SimpleNamespace
    from uav_downloader.web import converter, healthcheck as hc
    monkeypatch.setattr(converter, 'gdrive_available', lambda fresh=False: False)
    assert hc.check_gdrive()[0] == 'skip'
    monkeypatch.setattr(converter, 'gdrive_available', lambda fresh=False: True)

    def proc(rc, out=b'', err=b''):
        return lambda *a, **kw: SimpleNamespace(returncode=rc, stdout=out, stderr=err)
    st, detail = hc.check_gdrive(proc(1, err=b'x\nFailed: invalid_grant\n'))
    assert st == 'fail' and 'invalid_grant' in detail
    full = json.dumps({'total': 100, 'used': 97}).encode()
    assert hc.check_gdrive(proc(0, full))[0] == 'fail'
    ok = json.dumps({'total': 200e9, 'used': 50e9}).encode()
    st, detail = hc.check_gdrive(proc(0, ok))
    assert st == 'ok' and '150 GB free' in detail


def test_pikpak_rapidgator_lada_checks(monkeypatch, tmp_path):
    from uav_downloader.web import enhance, pikpak, rapidgator, healthcheck as hc
    monkeypatch.setattr(pikpak, 'available', lambda: False)
    assert hc.check_pikpak()[0] == 'skip'
    monkeypatch.setattr(pikpak, 'available', lambda: True)

    def bad(folder=''):
        raise ValueError('PikPak: token expired')
    monkeypatch.setattr(pikpak, 'list_folder', bad)
    assert hc.check_pikpak() == ('fail', 'PikPak: token expired')

    monkeypatch.setattr(rapidgator, '_store', None)
    assert hc.check_rapidgator()[0] == 'skip'

    class Store:
        def __init__(self, err=None):
            self.err = err

        def status(self):
            return {'configured': True, 'traffic_left': '5000000000'}

        def login(self):
            if self.err:
                raise rapidgator.RapidgatorError(self.err)
    monkeypatch.setattr(rapidgator, '_store', Store('Rapidgator login failed: bad password'))
    assert hc.check_rapidgator() == ('fail', 'Rapidgator login failed: bad password')
    monkeypatch.setattr(rapidgator, '_store', Store())
    st, detail = hc.check_rapidgator()
    assert st == 'ok' and '5 GB' in detail

    monkeypatch.setattr(enhance, 'lada_bin', lambda: None)
    assert hc.check_lada()[0] == 'skip'
    monkeypatch.setattr(enhance, 'lada_bin', lambda: '/bin/true')
    monkeypatch.setattr(enhance, 'lada_weights_dir', lambda: tmp_path)
    st, detail = hc.check_lada()
    assert st == 'fail' and 'v1.2_full' in detail
    for w in hc.LADA_WEIGHTS:
        (tmp_path / w).write_bytes(b'x')
    assert hc.check_lada()[0] == 'ok'
