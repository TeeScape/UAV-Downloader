"""Daily self-test of the AI subtitle pipeline, with alerts on breakage.

Runs the same code path real jobs use (ffmpeg audio extraction → WAV loader →
faster-whisper transcribe) on a 3-second synthetic clip, plus a cheap Groq key
check. Notifies on the first failure and again when it recovers, so a silent
break (e.g. a dependency upgrade) is caught before a user hits it.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

INTERVAL_SECONDS = 24 * 3600
FIRST_RUN_DELAY = 15 * 60
BUSY_RETRY_SECONDS = 30 * 60


def _check_ffmpeg_and_audio(tmp: str) -> tuple[str, str, str | None]:
    from uav_downloader.sites.base import locate_ffmpeg
    from uav_downloader.subtitles import engine

    ffmpeg = locate_ffmpeg()
    if not ffmpeg:
        return 'fail', 'ffmpeg not found', None
    clip = os.path.join(tmp, 'probe.mp4')
    proc = subprocess.run(
        [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-y',
         '-f', 'lavfi', '-i', 'sine=frequency=440:duration=3',
         '-f', 'lavfi', '-i', 'color=c=black:s=64x64:d=3',
         '-shortest', '-c:v', 'libx264', '-c:a', 'aac', clip],
        capture_output=True, timeout=60)
    if proc.returncode != 0:
        return 'fail', 'ffmpeg could not build test clip: ' + proc.stderr.decode(errors='replace')[-160:], None
    wav = os.path.join(tmp, 'audio.wav')
    engine._extract_audio(clip, wav, os.path.join(tmp, 'log.txt'), None)
    audio = engine._load_wav_for_whisper(wav)
    if isinstance(audio, str):
        return 'fail', 'Extracted WAV is not 16 kHz mono PCM16', None
    return 'ok', f'ffmpeg OK · {len(audio) / 16000:.1f}s audio decoded', wav


def _check_local_asr(wav: str | None) -> tuple[str, str]:
    from uav_downloader.subtitles import engine
    if not engine._faster_whisper_available():
        return 'skip', 'faster-whisper not installed'
    if wav is None:
        return 'fail', 'No test audio (ffmpeg step failed)'
    from faster_whisper import WhisperModel
    name = engine._system_whisper_model_name()
    started = time.monotonic()
    model = WhisperModel(name, device='cpu', compute_type='int8', cpu_threads=2)
    segments, info = model.transcribe(engine._load_wav_for_whisper(wav), language='ja', vad_filter=True)
    list(segments)
    return 'ok', f'{name} transcribed {info.duration:.1f}s in {time.monotonic() - started:.0f}s'


def _check_groq() -> tuple[str, str]:
    from uav_downloader.subtitles import engine
    key = engine.groq_api_key()
    if not key:
        return 'skip', 'No Groq API key configured'
    req = urllib.request.Request('https://api.groq.com/openai/v1/models',
                                 headers={'Authorization': 'Bearer ' + key, 'User-Agent': 'uav-healthcheck'})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return ('ok', 'Groq API key accepted') if resp.status == 200 else ('fail', f'Groq HTTP {resp.status}')
    except urllib.error.HTTPError as exc:
        return 'fail', 'Groq rejected the API key' if exc.code in (401, 403) else f'Groq HTTP {exc.code}'
    except Exception as exc:
        return 'fail', 'Groq unreachable: ' + type(exc).__name__


def _ping_models(base_url: str, key: str, label: str) -> tuple[str, str]:
    req = urllib.request.Request(base_url.rstrip('/') + '/models',
                                 headers={'Authorization': 'Bearer ' + key, 'User-Agent': 'uav-healthcheck'})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return ('ok', f'{label} key accepted') if resp.status == 200 else ('fail', f'{label} HTTP {resp.status}')
    except urllib.error.HTTPError as exc:
        return 'fail', f'{label} rejected the API key' if exc.code in (401, 403) else f'{label} HTTP {exc.code}'
    except Exception as exc:
        return 'fail', f'{label} unreachable: ' + type(exc).__name__


def check_translator(build_profile: Callable[[], object]) -> tuple[str, str]:
    """Thai subtitles need an LLM; resolve the same profile real jobs use."""
    try:
        profile = build_profile()
    except Exception as exc:
        return 'fail', str(exc)[:200]
    provider = getattr(profile, 'provider', 'local')
    if provider == 'local':
        return 'fail', 'No LLM translator set — Thai subtitles will fail. Set OpenAI or Groq in Settings › Translator'
    key = getattr(profile, 'api_key', '') or ''
    base = getattr(profile, 'base_url', '') or ''
    if not key or not base:
        return 'fail', f'{provider} translator has no API key'
    st, detail = _ping_models(base, key, provider.capitalize())
    model = getattr(profile, 'model', '')
    return st, detail + (f' · model {model}' if st == 'ok' and model else '')


def default_checks() -> list[tuple[str, str, str]]:
    """Run all checks; returns [(name, status, detail)]. status: ok | fail | skip."""
    results: list[tuple[str, str, str]] = []
    tmp = tempfile.mkdtemp(prefix='uav-health-')
    try:
        try:
            st, detail, wav = _check_ffmpeg_and_audio(tmp)
        except Exception as exc:
            st, detail, wav = 'fail', f'{type(exc).__name__}: {exc}'[:200], None
        results.append(('Audio extraction', st, detail))
        try:
            st, detail = _check_local_asr(wav)
        except Exception as exc:
            st, detail = 'fail', f'{type(exc).__name__}: {exc}'[:200]
        results.append(('Local Whisper', st, detail))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        st, detail = _check_groq()
    except Exception as exc:
        st, detail = 'fail', f'{type(exc).__name__}: {exc}'[:200]
    results.append(('Groq API', st, detail))
    return results


class SubtitleHealthCheck:
    def __init__(self, state_dir: Path, *, notifier=None, history=None,
                 is_busy: Callable[[], bool] | None = None,
                 checks: Callable[[], list[tuple[str, str, str]]] | None = None,
                 translator_profile: Callable[[], object] | None = None,
                 autostart: bool = True):
        self.path = Path(state_dir) / 'health.json'
        self._notifier = notifier
        self._history = history
        self._is_busy = is_busy or (lambda: False)
        if checks is None:
            def checks():
                rows = default_checks()
                if translator_profile is not None:
                    try:
                        st, detail = check_translator(translator_profile)
                    except Exception as exc:
                        st, detail = 'fail', f'{type(exc).__name__}: {exc}'[:200]
                    rows.append(('Thai translator', st, detail))
                return rows
        self._checks = checks
        self._lock = threading.Lock()
        self._running = False
        self._wake = threading.Event()
        self._state: dict = {'last_run': 0, 'ok': None, 'results': [], 'running': False, 'note': ''}
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(data, dict) and isinstance(data.get('results'), list):
                self._state.update({k: data[k] for k in ('last_run', 'ok', 'results') if k in data})
        except (OSError, ValueError):
            pass
        if autostart:
            threading.Thread(target=self._loop, daemon=True, name='uav-health').start()

    def status(self) -> dict:
        with self._lock:
            out = dict(self._state)
            out['running'] = self._running
            out['next_run'] = (out['last_run'] + INTERVAL_SECONDS) if out['last_run'] else 0
            return out

    def run_now(self) -> dict:
        with self._lock:
            if self._running:
                raise ValueError('Health check already running')
            if self._is_busy():
                raise ValueError('A subtitle job is running; try again when it finishes')
            self._running = True
        threading.Thread(target=self._run, daemon=True, name='uav-health-run').start()
        return self.status()

    def run(self) -> dict:
        """Synchronous run (used by the loop and tests)."""
        with self._lock:
            if self._running:
                return self.status()
            self._running = True
        self._run()
        return self.status()

    def _run(self) -> None:
        try:
            results = self._checks()
        except Exception as exc:
            results = [('Health check', 'fail', f'{type(exc).__name__}: {exc}'[:200])]
        ok = all(st != 'fail' for _, st, _ in results)
        rows = [{'name': n, 'status': st, 'detail': d} for n, st, d in results]
        with self._lock:
            was_ok = self._state.get('ok')
            self._state.update(last_run=time.time(), ok=ok, results=rows, note='')
            self._running = False
            try:
                tmp = self.path.with_suffix('.tmp')
                tmp.write_text(json.dumps({k: self._state[k] for k in ('last_run', 'ok', 'results')}), encoding='utf-8')
                os.replace(tmp, self.path)
            except OSError:
                pass
        failed = [r for r in rows if r['status'] == 'fail']
        if self._history is not None:
            self._history.record('health', 'completed' if ok else 'failed', 'AI subtitle self-test',
                                 detail='; '.join(f"{r['name']}: {r['detail']}" for r in (failed or rows))[:300])
        if self._notifier is not None:
            if not ok and was_ok is not False:
                self._notifier.notify('failed', 'AI subtitle self-test FAILED',
                                      '\n'.join(f"{r['name']}: {r['detail']}" for r in failed))
            elif ok and was_ok is False:
                self._notifier.notify('completed', 'AI subtitle self-test recovered', 'All checks passing again')

    def _loop(self) -> None:
        last = float(self._state.get('last_run') or 0)
        delay = max(FIRST_RUN_DELAY, last + INTERVAL_SECONDS - time.time()) if last else FIRST_RUN_DELAY
        while True:
            self._wake.wait(delay)
            if self._is_busy():
                with self._lock:
                    self._state['note'] = 'Skipped: subtitle job running; retrying in 30 min'
                delay = BUSY_RETRY_SECONDS
                continue
            self.run()
            delay = INTERVAL_SECONDS
