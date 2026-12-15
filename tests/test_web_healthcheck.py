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
