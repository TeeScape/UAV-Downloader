"""Make a small synthetic Japanese set for bench_asr.py (macOS `say` + ffmpeg).

    python scripts/make_asr_samples.py OUT_DIR

The text is known exactly, so no transcriber is needed. Synthetic voices are
clearer than people: use this to compare settings, not to claim an accuracy for
real films.
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

LINES = {
    'talk': ('Kyoko', [
        '昨日はどこに行ってたの？ずっと電話してたんだけど。',
        'ごめん、会社の飲み会で気づかなかった。',
        'もう、心配したんだからね。ご飯はもう食べた？',
        'まだだよ。冷蔵庫に何か残ってる？',
        'カレーなら少しあるから、温めてあげる。',
        'ありがとう。明日は早く帰るって約束するよ。',
        '本当に？じゃあ、駅前の新しいお店に行こうよ。',
    ]),
    'repeat': ('Kyoko', [
        'だめ、だめ、だめ、だめ、そこはだめ。',
        '待って、待って、待って、お願いだから待って。',
        'もっと、もっと、もっとゆっくり話して。',
        'はい、はい、はい、はい、わかりました。',
        '早く、早く、早く、早くこっちに来て。',
    ]),
}
NOISE = 'anoisesrc=color=pink:amplitude={}:sample_rate=16000:seed=7'
# name: (speech gain, pink noise amplitude)
CONDITIONS = {'clean': (1.0, 0.0), 'noisy': (0.5, 0.25), 'faint': (0.06, 0.03)}


def run(*command) -> None:
    subprocess.run([str(part) for part in command], check=True)


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    ffmpeg = ('ffmpeg', '-nostdin', '-loglevel', 'error', '-y')
    pcm = ('-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le')
    with tempfile.TemporaryDirectory() as work:
        for name, (voice, lines) in LINES.items():
            speech = Path(work) / f'{name}.aiff'
            run('say', '-v', voice, '-o', speech, ' [[slnc 900]] '.join(lines))
            for condition, (gain, noise) in CONDITIONS.items():
                target = out / f'{name}-{condition}.wav'
                run(*ffmpeg, '-i', speech, '-f', 'lavfi', '-i', NOISE.format(noise),
                    '-filter_complex',
                    f'[0:a]aresample=16000,volume={gain}[a];'
                    '[a][1:a]amix=inputs=2:duration=first:normalize=0',
                    *pcm, target)
                target.with_suffix('.ref.txt').write_text(
                    '\n'.join(lines) + '\n', encoding='utf-8')
    silent = out / 'nospeech-noise.wav'
    run(*ffmpeg, '-f', 'lavfi', '-i', NOISE.format(0.1), '-t', '20', *pcm, silent)
    silent.with_suffix('.ref.txt').write_text('', encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())
