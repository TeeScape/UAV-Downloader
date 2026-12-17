"""Persisted name/term glossary for LLM subtitle translation (state/glossary.json).

Entries: {"src": Japanese term, "th": Thai, "en": English, "zh": Taiwan Chinese}; at least
one translation is required. Sources are NFKC-normalized because the engine matches
against NFKC-normalized cue text.
"""
from __future__ import annotations

import json
import os
import threading
import unicodedata
from pathlib import Path

MAX_ENTRIES = 300
MAX_SRC = 60
MAX_DST = 80
FIELDS = ('th', 'en', 'zh')
MAX_TEXT = 64 * 1024  # the editor text as typed (keeps # comment lines and order)


def _clean(value, limit: int, what: str) -> str:
    if value is None:
        return ''
    if not isinstance(value, str):
        raise ValueError(f'{what} must be text')
    text = ' '.join(unicodedata.normalize('NFKC', value).split())
    if len(text) > limit:
        raise ValueError(f'{what} must be at most {limit} characters')
    return text


def validate_entries(raw) -> list[dict]:
    if not isinstance(raw, list):
        raise ValueError('entries must be a list')
    if len(raw) > MAX_ENTRIES:
        raise ValueError(f'At most {MAX_ENTRIES} glossary entries')
    out: list[dict] = []
    seen: set[str] = set()
    for n, item in enumerate(raw, 1):
        if not isinstance(item, dict) or set(item) - {'src', *FIELDS}:
            raise ValueError(f'Entry {n}: expected src, th, en, zh')
        src = _clean(item.get('src'), MAX_SRC, f'Entry {n} source')
        if not src:
            raise ValueError(f'Entry {n}: source term is empty')
        row = {'src': src, **{f: _clean(item.get(f), MAX_DST, f'Entry {n} {f}') for f in FIELDS}}
        if not any(row[f] for f in FIELDS):
            raise ValueError(f'Entry {n} ({src}): add at least one translation')
        if src in seen:
            raise ValueError(f'Entry {n}: "{src}" is listed twice')
        seen.add(src)
        out.append(row)
    return out


class GlossaryStore:
    def __init__(self, state_dir: Path):
        self.path = Path(state_dir) / 'glossary.json'
        self._lock = threading.Lock()
        self._entries: list[dict] = []
        self._text = ''
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            self._entries = validate_entries(data.get('entries', []) if isinstance(data, dict) else [])
            text = data.get('text') if isinstance(data, dict) else None
            self._text = text if isinstance(text, str) and len(text) <= MAX_TEXT else ''
        except (OSError, ValueError):
            pass

    def entries(self) -> list[dict]:
        with self._lock:
            return [dict(e) for e in self._entries]

    def status(self) -> dict:
        with self._lock:
            text = self._text
        return {'entries': self.entries(), 'text': text, 'max_entries': MAX_ENTRIES}

    def replace(self, raw, text=None) -> dict:
        """Replace all entries. `text` is the editor text they came from, stored only so the
        editor can show comments again; translation uses `entries` alone."""
        entries = validate_entries(raw)
        if text is None:
            text = ''
        if not isinstance(text, str) or len(text) > MAX_TEXT:
            raise ValueError('Glossary text is too long')
        payload = json.dumps({'version': 1, 'entries': entries, 'text': text}, ensure_ascii=False).encode('utf-8')
        with self._lock:
            tmp = self.path.with_suffix('.tmp')
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'wb') as fh:
                fh.write(payload)
            os.replace(tmp, self.path)
            self._entries = entries
            self._text = text
        return self.status()
