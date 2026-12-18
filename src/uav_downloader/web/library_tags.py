"""User tags for Library videos, keyed by path relative to the download root.

state/library_tags.json = {"version": 1, "tags": {"Folder/video.mp4": ["favourite", "to-sub"]}}.
Tags are NFKC-normalized, single-spaced, 1–24 characters, no commas; matching is
case-insensitive and the first spelling used is kept. Entries for files that no longer
exist are dropped the next time the library is listed.
"""
from __future__ import annotations

import json
import os
import threading
import unicodedata
from pathlib import Path

MAX_TAG_LEN = 24
MAX_TAGS_PER_VIDEO = 20
MAX_PATHS_PER_CALL = 500
MAX_TAGGED = 20000


def clean_tag(value) -> str:
    if not isinstance(value, str):
        raise ValueError('Tags must be text')
    tag = ' '.join(unicodedata.normalize('NFKC', value).split())
    if not tag:
        raise ValueError('Tag is empty')
    if len(tag) > MAX_TAG_LEN:
        raise ValueError(f'Tags must be at most {MAX_TAG_LEN} characters')
    if ',' in tag or any(ord(c) < 32 for c in tag):
        raise ValueError('Tags cannot contain commas')
    return tag


def _clean_list(raw, field: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_TAGS_PER_VIDEO:
        raise ValueError(f'{field} must be a list of up to {MAX_TAGS_PER_VIDEO} tags')
    out: list[str] = []
    for v in raw:
        t = clean_tag(v)
        if t.casefold() not in (o.casefold() for o in out):
            out.append(t)
    return out


class LibraryTags:
    def __init__(self, state_dir: Path):
        self.path = Path(state_dir) / 'library_tags.json'
        self._lock = threading.Lock()
        self._tags: dict[str, list[str]] = {}
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            raw = data.get('tags') if isinstance(data, dict) else None
            if isinstance(raw, dict):
                for rel, tags in list(raw.items())[:MAX_TAGGED]:
                    try:
                        clean = _clean_list(tags, 'tags')
                    except ValueError:
                        continue
                    if isinstance(rel, str) and rel and clean:
                        self._tags[rel] = clean
        except (OSError, ValueError):
            pass

    def _save_locked(self) -> None:
        payload = json.dumps({'version': 1, 'tags': self._tags}, ensure_ascii=False).encode('utf-8')
        tmp = self.path.with_suffix('.tmp')
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'wb') as fh:
            fh.write(payload)
        os.replace(tmp, self.path)

    def _canonical_locked(self) -> dict[str, str]:
        """casefold -> first spelling seen, so 'Fav' and 'fav' share one tag."""
        seen: dict[str, str] = {}
        for tags in self._tags.values():
            for t in tags:
                seen.setdefault(t.casefold(), t)
        return seen

    def attach(self, payload: dict) -> None:
        """Add v['tags'] to each library video and payload['all_tags']; prune vanished paths."""
        videos = payload.get('videos') or []
        live = {v.get('path') for v in videos}
        counts: dict[str, int] = {}
        with self._lock:
            gone = [p for p in self._tags if p not in live]
            # Only prune when the scan saw videos: an empty or failed scan must not wipe tags.
            if gone and videos:
                for p in gone:
                    del self._tags[p]
                try:
                    self._save_locked()
                except OSError:
                    pass
            for v in videos:
                tags = list(self._tags.get(v.get('path'), []))
                v['tags'] = tags
                for t in tags:
                    counts[t] = counts.get(t, 0) + 1
        payload['all_tags'] = [{'tag': t, 'count': n}
                               for t, n in sorted(counts.items(), key=lambda kv: kv[0].casefold())]

    def rename(self, old: str, new: str) -> None:
        """Carry tags along when a video, or a folder of videos, is renamed or moved."""
        old, new = str(old or '').strip('/'), str(new or '').strip('/')
        if not old or not new or old == new:
            return
        with self._lock:
            moved = False
            for rel in list(self._tags):
                if rel == old:
                    dest = new
                elif rel.startswith(old + '/'):
                    dest = new + rel[len(old):]
                else:
                    continue
                tags = self._tags.pop(rel)
                merged = list(self._tags.get(dest, []))
                for t in tags:
                    if t.casefold() not in (m.casefold() for m in merged):
                        merged.append(t)
                self._tags[dest] = merged[:MAX_TAGS_PER_VIDEO]
                moved = True
            if moved:
                try:
                    self._save_locked()
                except OSError:
                    pass

    def update(self, paths: list[str], add=None, remove=None) -> dict:
        add_l, remove_l = _clean_list(add, 'add'), _clean_list(remove, 'remove')
        if not add_l and not remove_l:
            raise ValueError('Give tags to add or remove')
        if not isinstance(paths, list) or not 1 <= len(paths) <= MAX_PATHS_PER_CALL:
            raise ValueError(f'Select 1–{MAX_PATHS_PER_CALL} videos')
        drop = {t.casefold() for t in remove_l}
        with self._lock:
            canon = self._canonical_locked()
            add_c = [canon.get(t.casefold(), t) for t in add_l]
            snapshot = {p: list(v) for p, v in self._tags.items()}
            for rel in paths:
                cur = [t for t in self._tags.get(rel, []) if t.casefold() not in drop]
                for t in add_c:
                    if t.casefold() not in (c.casefold() for c in cur):
                        cur.append(t)
                if len(cur) > MAX_TAGS_PER_VIDEO:
                    self._tags = snapshot
                    raise ValueError(f'A video can have at most {MAX_TAGS_PER_VIDEO} tags')
                if cur:
                    self._tags[rel] = cur
                else:
                    self._tags.pop(rel, None)
            if len(self._tags) > MAX_TAGGED:
                self._tags = snapshot
                raise ValueError('Too many tagged videos')
            try:
                self._save_locked()
            except OSError:
                self._tags = snapshot
                raise ValueError('Could not save tags')
            return {'tags': {p: list(self._tags.get(p, [])) for p in paths}}
