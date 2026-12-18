"""Regression tests for the 2026-12-17 max code review fixes."""
import io
import json

import pytest

from uav_downloader.subtitles import engine, llm
from uav_downloader.web import notify
from uav_downloader.web.library import TranslationLlmStore


def test_groq_response_parsed_like_openai(monkeypatch):
    body = {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps({'translations': ['x']})}}]}
    monkeypatch.setattr(llm, '_read_response_json', lambda *a, **k: body)
    try:
        llm._parse_response(io.BytesIO(b''), 'groq', [{'id': 1, 'text': 'a'}])
    except llm.LlmTranslationError as exc:
        assert 'invalid response structure' not in str(exc)


def test_groq_translator_model_round_trips(tmp_path):
    store = TranslationLlmStore(tmp_path)
    status = store.update(provider='groq', groq_model='qwen/qwen3-32b')
    assert status['groq_llm_model'] == 'qwen/qwen3-32b'
    assert store.status()['groq_llm_model'] == 'qwen/qwen3-32b'


@pytest.mark.parametrize('url', ['https://127.1/x', 'https://2130706433/', 'https://0x7f000001/',
                                 'https://localhost./', 'https://a.localhost/'])
def test_webhook_rejects_loopback_aliases(url):
    with pytest.raises(ValueError):
        notify._validate_https_url(url)


def test_webhook_urls_masked_and_kept_on_resave(tmp_path):
    n = notify.WebhookNotifier(tmp_path)
    secret = 'https://discord.com/api/webhooks/1/SECRETTOKEN'
    n._config['discord_url'] = secret
    shown = n.get_public_config()['discord_url']
    assert 'SECRET' not in shown
    import unittest.mock as um
    with um.patch.object(notify, '_check_public_host', lambda *a, **k: None):
        n.update({'discord_url': shown, 'enabled': True})
    assert n._config['discord_url'] == secret


def test_tags_follow_folder_rename(tmp_path):
    from uav_downloader.web.library_tags import LibraryTags
    t = LibraryTags(tmp_path)
    t.update(['A/B/x.mp4', 'A/y.mp4', 'C/z.mp4'], add=['fav'])
    t.rename('A', 'Z')
    assert set(t._tags) == {'Z/B/x.mp4', 'Z/y.mp4', 'C/z.mp4'}


def test_supjav_proxy_wins_over_global_routes(monkeypatch):
    from uav_downloader.core import config
    monkeypatch.setenv('UAV_SUPJAV_PROXY', 'socks5h://127.0.0.1:40000')
    assert config.site_proxy_request_kwargs('supjav')['proxies']['https'] == 'socks5h://127.0.0.1:40000'
    monkeypatch.delenv('UAV_SUPJAV_PROXY')
    assert config.site_proxy_request_kwargs('supjav') == config.proxy_request_kwargs()


def test_admin_settings_persist_only_changed_keys(tmp_path, monkeypatch):
    from uav_downloader.web.auth import AdminRuntimeSettings
    monkeypatch.setenv('UAV_123AV_PROXY', 'socks5h://127.0.0.1:1')
    monkeypatch.setenv('UAV_DISK_WARN_GB', '15')
    s = AdminRuntimeSettings(tmp_path)
    s.update({'disk_warn_gb': 30, 'proxy_123av': 'socks5h://127.0.0.1:1'})
    saved = json.loads((tmp_path / 'admin_settings.json').read_text())
    assert saved == {'disk_warn_gb': 30}
