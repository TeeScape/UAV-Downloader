import wave

import numpy as np

from uav_downloader.subtitles.engine import _load_wav_for_whisper


def _write(path, rate=16000, ch=1, samples=(0, 16384, -32768, 32767)):
    with wave.open(str(path), 'wb') as wf:
        wf.setnchannels(ch); wf.setsampwidth(2); wf.setframerate(rate)
        wf.writeframes(np.array(samples * ch, dtype='<i2').tobytes())


def test_pcm16_mono_16k_becomes_float_array(tmp_path):
    p = tmp_path / 'a.wav'
    _write(p)
    audio = _load_wav_for_whisper(str(p))
    assert isinstance(audio, np.ndarray) and audio.dtype == np.float32
    assert np.allclose(audio, [0.0, 0.5, -1.0, 32767 / 32768])


def test_other_layouts_fall_back_to_path(tmp_path):
    p = tmp_path / 'b.wav'
    _write(p, rate=44100)
    assert _load_wav_for_whisper(str(p)) == str(p)
    assert _load_wav_for_whisper(str(tmp_path / 'missing.wav')) == str(tmp_path / 'missing.wav')
