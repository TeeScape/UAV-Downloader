"""Measure Japanese ASR accuracy (CER) through the app's own recognisers.

    python scripts/bench_asr.py SAMPLES_DIR --variant faster-whisper:large-v3-turbo

SAMPLES_DIR holds pairs: clip.(wav|mp3|m4a|flac|mp4|mkv) plus clip.ref.txt or
clip.ref.srt with the human-checked Japanese. An empty clip.ref.txt means "no
speech", so everything recognised there is invented text.

A variant is ENGINE:MODEL[,option=value...]. Options override faster-whisper's
transcribe() arguments for that run only, e.g.
    faster-whisper:large-v3-turbo,no_repeat_ngram_size=0,repetition_penalty=1
Groq variants (groq:whisper-large-v3) upload the audio and need --allow-upload
and GROQ_API_KEY.

CER = (wrong + missing + extra) / reference characters, ignoring punctuation,
spaces, character width and hiragana/katakana choice. Kanji/kana spelling differences count as errors, so
compare variants on the same clips rather than reading one number as absolute.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import functools
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from uav_downloader.subtitles import engine

MEDIA_SUFFIXES = ('.wav', '.mp3', '.m4a', '.flac', '.mp4', '.mkv')
KATAKANA_TO_HIRAGANA = {code: code - 0x60 for code in range(0x30A1, 0x30F7)}
DEFAULT_VARIANT = 'faster-whisper:large-v3-turbo'


def normalize(text: str) -> str:
    """Keep letters and digits only, with katakana folded to hiragana."""
    folded = unicodedata.normalize('NFKC', text).lower().translate(KATAKANA_TO_HIRAGANA)
    return ''.join(c for c in folded if unicodedata.category(c)[0] in 'LN')


def edit_counts(reference: str, hypothesis: str) -> tuple[int, int, int]:
    """Return (wrong, missing, extra) characters of a minimal alignment."""
    row = [(j, 0, 0, j) for j in range(len(hypothesis) + 1)]
    for i, expected in enumerate(reference, 1):
        previous, row = row, [(i, 0, i, 0)]
        for j, actual in enumerate(hypothesis, 1):
            cost, wrong, missing, extra = previous[j - 1]
            if expected == actual:
                best = previous[j - 1]
            else:
                best = (cost + 1, wrong + 1, missing, extra)
            cost, wrong, missing, extra = previous[j]
            if cost + 1 < best[0]:
                best = (cost + 1, wrong, missing + 1, extra)
            cost, wrong, missing, extra = row[j - 1]
            if cost + 1 < best[0]:
                best = (cost + 1, wrong, missing, extra + 1)
            row.append(best)
    return row[-1][1:]


def find_samples(root: Path) -> list[tuple[Path, str]]:
    samples = []
    for media in sorted(root.iterdir()):
        if media.suffix.lower() not in MEDIA_SUFFIXES:
            continue
        text_ref = media.with_suffix('.ref.txt')
        srt_ref = media.with_suffix('.ref.srt')
        if text_ref.is_file():
            reference = text_ref.read_text(encoding='utf-8-sig')
        elif srt_ref.is_file():
            cues = engine.parse_srt(srt_ref.read_text(encoding='utf-8-sig'))
            reference = '\n'.join(cue.text for cue in cues)
        else:
            raise SystemExit(f'{media.name}: missing {text_ref.name} or {srt_ref.name}')
        samples.append((media, reference))
    if not samples:
        raise SystemExit(f'No samples in {root}')
    return samples


def parse_variant(spec: str) -> tuple[str, str, dict]:
    head, *pairs = spec.split(',')
    name, _, model = head.partition(':')
    if name not in ('faster-whisper', 'groq') or not model:
        raise SystemExit(f'Bad variant {spec!r}: use faster-whisper:MODEL or groq:MODEL')
    options = {}
    for pair in pairs:
        key, separator, value = pair.partition('=')
        if not separator:
            raise SystemExit(f'Bad option {pair!r}: use name=value')
        try:
            options[key] = json.loads(value)
        except ValueError:
            options[key] = value
    if options and name == 'groq':
        raise SystemExit('Options only apply to faster-whisper variants')
    return name, model, options


@contextmanager
def shared_models():
    """Load each faster-whisper model once instead of once per clip."""
    try:
        import faster_whisper
    except ImportError:
        yield
        return
    original = faster_whisper.WhisperModel
    faster_whisper.WhisperModel = functools.lru_cache(maxsize=1)(original)
    try:
        yield
    finally:
        faster_whisper.WhisperModel = original


@contextmanager
def transcribe_overrides(options: dict):
    """Change transcribe() arguments without touching the app's settings."""
    if not options:
        yield
        return
    from faster_whisper.transcribe import WhisperModel
    original = WhisperModel.transcribe

    def patched(self, audio, **kwargs):
        return original(self, audio, **{**kwargs, **options})

    WhisperModel.transcribe = patched
    try:
        yield
    finally:
        WhisperModel.transcribe = original


def recognise(name: str, model: str, options: dict, wav: str, work: str) -> str:
    base, log = os.path.join(work, 'out'), os.path.join(work, 'asr.log')
    if name == 'groq':
        output = engine._run_groq_whisper(model, wav, base, log, None)
    else:
        with transcribe_overrides(options):
            output = engine._run_faster_whisper(model, wav, base, log, None)
    if not output:
        return ''
    cues = engine.parse_srt(Path(output).read_text(encoding='utf-8'))
    return '\n'.join(cue.text for cue in cues)


def measure(samples, specs, json_path: Path | None = None) -> list[dict]:
    results = []
    for spec in specs:
        name, model, options = parse_variant(spec)
        for media, reference in samples:
            with tempfile.TemporaryDirectory(prefix='uav-bench-asr-') as work:
                wav = os.path.join(work, 'audio.wav')
                engine._extract_audio(
                    str(media), wav, os.path.join(work, 'audio.log'), None)
                seconds = engine._wav_duration_seconds(wav)
                started = time.monotonic()
                text = recognise(name, model, options, wav, work)
                elapsed = time.monotonic() - started
            expected = normalize(reference)
            wrong, missing, extra = edit_counts(expected, normalize(text))
            results.append({
                'variant': spec, 'sample': media.stem, 'chars': len(expected),
                'wrong': wrong, 'missing': missing, 'extra': extra,
                'audio_s': round(seconds, 1), 'elapsed_s': round(elapsed, 1),
                'text': text,
            })
            print(format_row(results[-1]), flush=True)
            if json_path:  # after every clip, so an interrupted run keeps its results
                json_path.write_text(
                    json.dumps(results, ensure_ascii=False, indent=1), encoding='utf-8')
    return results


def cer(row: dict) -> float | None:
    if not row['chars']:
        return None
    return (row['wrong'] + row['missing'] + row['extra']) / row['chars']


def format_row(row: dict) -> str:
    rate = cer(row)
    shown = '   n/a' if rate is None else f'{rate:6.1%}'
    return (f"{shown}  wrong {row['wrong']:4} missing {row['missing']:4} "
            f"extra {row['extra']:4} / {row['chars']:5}  "
            f"{row['elapsed_s']:6.1f}s for {row['audio_s']:6.1f}s  "
            f"{row['sample']}  [{row['variant']}]")


def totals(results: list[dict]) -> list[dict]:
    """Pool clips with speech; no-speech clips would distort the rate."""
    pooled: dict[str, dict] = {}
    for row in results:
        if not row['chars']:
            continue
        total = pooled.setdefault(row['variant'], {
            'variant': row['variant'], 'sample': 'TOTAL',
            **dict.fromkeys(
                ('chars', 'wrong', 'missing', 'extra', 'audio_s', 'elapsed_s'), 0)})
        for key in ('chars', 'wrong', 'missing', 'extra', 'audio_s', 'elapsed_s'):
            total[key] += row[key]
    return list(pooled.values())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('samples', type=Path)
    parser.add_argument('--variant', action='append', metavar='ENGINE:MODEL[,k=v]')
    parser.add_argument('--json', type=Path, help='also write results and recognised text')
    parser.add_argument('--allow-upload', action='store_true',
                        help='permit groq variants to send the audio to Groq')
    args = parser.parse_args(argv)
    specs = args.variant or [DEFAULT_VARIANT]
    names = [parse_variant(spec)[0] for spec in specs]
    if 'groq' in names and not args.allow_upload:
        raise SystemExit('groq variants upload the audio: add --allow-upload to agree')
    with shared_models():
        results = measure(find_samples(args.samples), specs, args.json)
    print()
    for row in totals(results):
        print(format_row(row))
    return 0


if __name__ == '__main__':
    sys.exit(main())
