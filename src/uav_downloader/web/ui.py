"""Dependency-free responsive UI. User content is always rendered as text."""
from __future__ import annotations

from pathlib import Path

FAVICON_SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<rect width="64" height="64" rx="16" fill="#292929"/>
<path d="M32 15v22m0 0-9-9m9 9 9-9" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M17 44v3a4 4 0 0 0 4 4h22a4 4 0 0 0 4-4v-3" fill="none" stroke="#fff" stroke-width="4.5" stroke-linecap="round"/>
</svg>'''

_STATIC_DIR = Path(__file__).with_name('static')

HTML = (_STATIC_DIR / 'index.html').read_text(encoding='utf-8')
# /app.css is the generated Spectrum tokens followed by our own rules.
CSS = '\n'.join((_STATIC_DIR / name).read_text(encoding='utf-8') for name in ('tokens.css', 'app.css'))
FONT_FILES = {f'/fonts/{name}.woff2': (_STATIC_DIR / 'fonts' / f'{name}-Variable.woff2').read_bytes()
              for name in ('SourceSans3', 'NotoSansThai')}
# The UI script is split by feature into classic scripts that share one global scope.
# Order matters: index.html loads them with ``defer`` in this order, ``core`` first and
# ``session`` (which connects on load) last.
JS_ORDER = ('core', 'system', 'tasks', 'admin', 'queue', 'player', 'library',
            'subtitles', 'watch', 'files', 'history', 'pikpak', 'session')
JS_FILES = {f'/js/{name}.js': (_STATIC_DIR / 'js' / f'{name}.js').read_text(encoding='utf-8')
            for name in JS_ORDER}
# All modules joined in load order: what tests, the DOM harness and verify.sh inspect.
JS = '\n'.join(JS_FILES.values())
