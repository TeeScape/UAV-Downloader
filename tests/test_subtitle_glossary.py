import json
import os
from types import SimpleNamespace

import pytest

from uav_downloader.subtitles import engine, glossary, llm
from uav_downloader.web.glossary_store import GlossaryStore, validate_entries

ENTRIES = [
    {'src': '三上悠亜', 'th': 'มิคามิ ยูอะ', 'en': 'Yua Mikami'},
    {'src': '三上', 'th': 'มิคามิ'},
    {'src': '河北彩花', 'en': 'Saika Kawakita'},
]


@pytest.fixture(autouse=True)
def _reset_provider():
    yield
    glossary.set_provider(None)


def test_store_validation_and_persistence(tmp_path):
    st = GlossaryStore(tmp_path)
    out = st.replace([{'src': ' ＡＢＣ  三上 ', 'th': 'เอบีซี'}])
    assert out['entries'] == [{'src': 'ABC 三上', 'th': 'เอบีซี', 'en': '', 'zh': ''}]  # NFKC + spaces
    if os.name == 'posix':
        assert (tmp_path / 'glossary.json').stat().st_mode & 0o777 == 0o600
    assert GlossaryStore(tmp_path).entries() == out['entries']
    for bad in ('x', [{'src': ''}], [{'src': 'a'}], [{'src': 'a', 'th': 'x', 'note': 1}],
                [{'src': 'a', 'th': 'x'}, {'src': 'a', 'en': 'y'}], [{'src': 'a' * 61, 'th': 'x'}],
                [{'src': 'a', 'th': 5}], [{'src': str(i), 'th': 'x'} for i in range(301)]):
        with pytest.raises(ValueError):
            validate_entries(bad)
    assert GlossaryStore(tmp_path).entries() == out['entries']   # a rejected save changes nothing


def test_terms_for_target_and_occurrence():
    assert glossary.terms_for('th', ['三上悠亜です']) == []          # no provider registered
    glossary.set_provider(lambda: ENTRIES)
    assert glossary.terms_for('th', ['三上悠亜です']) == [('三上悠亜', 'มิคามิ ยูอะ'), ('三上', 'มิคามิ')]
    assert glossary.terms_for('en', ['河北彩花さん']) == [('河北彩花', 'Saika Kawakita')]
    assert glossary.terms_for('th', ['河北彩花さん']) == []          # no Thai for that term
    assert glossary.terms_for('ko', ['三上']) == []
    glossary.set_provider(lambda: (_ for _ in ()).throw(RuntimeError('boom')))
    assert glossary.terms_for('th', ['三上']) == []                  # a broken store never breaks translation


def test_payload_only_lists_terms_in_this_batch():
    settings = llm.LlmTranslationSettings(enabled=True, provider='openai', model='gpt-4o-mini')
    terms = [('三上悠亜', 'มิคามิ ยูอะ'), ('河北彩花', 'คาวาคิตะ ไซกะ')]
    _, payload = llm._request_payload([{'id': 0, 'text': '三上悠亜です'}], settings, 'k', 'Japanese', 'Thai',
                                      glossary=terms)
    user = payload['messages'][1]['content']
    assert 'Glossary' in user and 'มิคามิ ยูอะ' in user and 'คาวาคิตะ' not in user
    _, plain = llm._request_payload([{'id': 0, 'text': 'こんにちは'}], settings, 'k', 'Japanese', 'Thai',
                                    glossary=terms)
    assert 'Glossary' not in plain['messages'][1]['content']


def test_engine_passes_glossary_and_skips_cache_for_glossed_cues(monkeypatch):
    glossary.set_provider(lambda: ENTRIES)
    seen = {}

    def fake_llm(texts, settings, **kw):
        seen['texts'], seen['glossary'] = list(texts), kw.get('glossary')
        return llm.LlmTranslationResult(tuple('แปล' + str(i) for i in range(len(texts))),
                                         'openai', 'gpt-4o-mini', len(texts), 1)

    def fake_lookup(sources, *a):
        seen['lookup'] = list(sources)
        return {s: 'แคช' for s in sources}

    monkeypatch.setattr(llm, 'translate_cues', fake_llm)
    monkeypatch.setattr(engine, '_translation_memory_lookup', fake_lookup)
    monkeypatch.setattr(engine, '_translation_memory_store', lambda *a: None)
    profile = SimpleNamespace(provider='openai', model='gpt-4o-mini', base_url='', api_key='sk-test')
    out = engine._translate_api_direct(['三上悠亜さん、こんにちは', 'ありがとう'], 'ja', 'th', 'translate',
                                       None, None, profile)
    assert seen['lookup'] == ['ありがとう']                   # glossed cue never read from cache
    assert seen['texts'] == ['三上悠亜さん,こんにちは']                # engine-normalized cue
    assert seen['glossary'][0] == ('三上悠亜', 'มิคามิ ยูอะ')
    assert out[1] == 'แคช' and out[0].startswith('แปล')


def test_store_keeps_editor_text(tmp_path):
    import pytest
    from uav_downloader.web.glossary_store import GlossaryStore, MAX_TEXT
    s = GlossaryStore(tmp_path)
    text = '# actresses\n三上 = มิคามิ\n\n# places\n東京 = โตเกียว | Tokyo'
    s.replace([{'src': '三上', 'th': 'มิคามิ'}, {'src': '東京', 'th': 'โตเกียว', 'en': 'Tokyo'}], text)
    again = GlossaryStore(tmp_path).status()
    assert again['text'] == text and len(again['entries']) == 2
    s.replace([{'src': '三上', 'th': 'มิคามิ'}])                 # old clients: no text
    assert GlossaryStore(tmp_path).status()['text'] == ''
    with pytest.raises(ValueError):
        s.replace([], 'x' * (MAX_TEXT + 1))
    with pytest.raises(ValueError):
        s.replace([], 5)
