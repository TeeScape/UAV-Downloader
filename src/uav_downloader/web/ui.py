"""Dependency-free responsive UI. User content is always rendered as text."""
from __future__ import annotations

from pathlib import Path

FAVICON_SVG = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#4f8bff"/><stop offset="100%" stop-color="#6a5cff"/></linearGradient></defs>
<rect width="64" height="64" rx="16" fill="url(#g)"/>
<path d="M32 15v22m0 0-9-9m9 9 9-9" fill="none" stroke="#fff" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M17 44v3a4 4 0 0 0 4 4h22a4 4 0 0 0 4-4v-3" fill="none" stroke="#fff" stroke-width="4.5" stroke-linecap="round"/>
</svg>'''

_STATIC_DIR = Path(__file__).with_name('static')

HTML = (_STATIC_DIR / 'index.html').read_text(encoding='utf-8')
CSS = (_STATIC_DIR / 'app.css').read_text(encoding='utf-8')
JS = (_STATIC_DIR / 'app.js').read_text(encoding='utf-8')
