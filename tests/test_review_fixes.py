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
