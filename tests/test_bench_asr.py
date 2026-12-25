import importlib.util
import json
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    'bench_asr', Path(__file__).resolve().parents[1] / 'scripts' / 'bench_asr.py')
bench = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(bench)


def test_normalize_ignores_punctuation_space_and_width():
    assert bench.normalize('「カレー」、 ＡＢ１２！\n') == 'かれーab12'
    assert bench.normalize('ダメ') == bench.normalize('だめ')


@pytest.mark.parametrize('reference, hypothesis, expected', [
    ('あいう', 'あいう', (0, 0, 0)),
    ('あいう', 'あえう', (1, 0, 0)),
    ('あいう', 'あう', (0, 1, 0)),
    ('あいう', 'あいいう', (0, 0, 1)),
    ('あいう', '', (0, 3, 0)),
    ('', 'あい', (0, 0, 2)),
])
def test_edit_counts(reference, hypothesis, expected):
    assert bench.edit_counts(reference, hypothesis) == expected


def test_find_samples_reads_txt_and_srt_and_rejects_missing_reference(tmp_path):
    (tmp_path / 'a.wav').touch()
    (tmp_path / 'a.ref.txt').write_text('はい', encoding='utf-8')
    (tmp_path / 'b.mp4').touch()
    (tmp_path / 'b.ref.srt').write_text(
        '1\n00:00:01,000 --> 00:00:02,000\nいいえ\n', encoding='utf-8')
    assert [ref for _, ref in bench.find_samples(tmp_path)] == ['はい', 'いいえ']
    (tmp_path / 'c.wav').touch()
    with pytest.raises(SystemExit, match='c.wav'):
        bench.find_samples(tmp_path)


def test_parse_variant():
    assert bench.parse_variant('faster-whisper:m,beam_size=1,vad_filter=false') == (
        'faster-whisper', 'm', {'beam_size': 1, 'vad_filter': False})
    for bad in ('nope:m', 'faster-whisper', 'faster-whisper:m,x', 'groq:m,beam_size=1'):
        with pytest.raises(SystemExit):
            bench.parse_variant(bad)


def test_groq_needs_explicit_upload_consent(tmp_path, monkeypatch):
    monkeypatch.setattr(bench, 'measure', lambda *a: pytest.fail('must not run'))
    with pytest.raises(SystemExit, match='allow-upload'):
        bench.main([str(tmp_path), '--variant', 'groq:whisper-large-v3'])


def test_measure_scores_and_totals_skip_no_speech(tmp_path, monkeypatch):
    for name, ref in (('a', 'あいうえ'), ('quiet', '')):
        (tmp_path / f'{name}.wav').touch()
        (tmp_path / f'{name}.ref.txt').write_text(ref, encoding='utf-8')
    monkeypatch.setattr(bench.engine, '_extract_audio', lambda *a: None)
    monkeypatch.setattr(bench, 'recognise', lambda *a: 'あいう')
    results = bench.measure(bench.find_samples(tmp_path), [bench.DEFAULT_VARIANT], tmp_path / 'out.json')
    assert len(json.loads((tmp_path / 'out.json').read_text(encoding='utf-8'))) == 2
    total, = bench.totals(results)
    assert (total['chars'], total['missing'], bench.cer(total)) == (4, 1, 0.25)
    assert results[1]['extra'] == 3 and bench.cer(results[1]) is None
