"""User glossary hook for LLM subtitle translation (names and fixed terms).

The web app registers a provider returning entries like
``{'src': '三上悠亜', 'th': 'มิคามิ ยูอะ', 'en': 'Yua Mikami', 'zh': ''}``.
The engine asks for the terms that actually occur in the cues being translated,
so prompts stay small and an empty glossary changes nothing.
"""
from __future__ import annotations

from typing import Callable, Iterable, Optional

MAX_TERMS_PER_BATCH = 40
_TARGET_FIELD = {'th': 'th', 'en': 'en', 'zh-TW': 'zh'}
_provider: Optional[Callable[[], list[dict]]] = None


def _norm(term: str) -> str:
    """Match the engine's cue keys (NFKC, Japanese comma/period folded)."""
    from uav_downloader.subtitles.domain import normalize_cue
    try:
        return normalize_cue(term) or term
    except Exception:
        return term


def set_provider(fn: Optional[Callable[[], list[dict]]]) -> None:
    global _provider
    _provider = fn


def terms_for(target_language: str, texts: Iterable[str]) -> list[tuple[str, str]]:
    """(source, translation) pairs for target_language whose source occurs in texts.

    Longer source terms come first so a full name wins over a shorter part of it.
    """
    field = _TARGET_FIELD.get(target_language)
    if field is None or _provider is None:
        return []
    try:
        entries = list(_provider() or [])
    except Exception:
        return []
    blob = '\n'.join(str(t or '') for t in texts)
    out: list[tuple[str, str]] = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        src, dst = _norm(str(e.get('src') or '')), str(e.get(field) or '')
        if src and dst and src in blob:
            out.append((src, dst))
    out.sort(key=lambda p: -len(p[0]))
    return out


def for_batch(terms: Iterable[tuple[str, str]], texts: Iterable[str]) -> list[tuple[str, str]]:
    blob = '\n'.join(texts)
    return [p for p in terms if p[0] in blob][:MAX_TERMS_PER_BATCH]
