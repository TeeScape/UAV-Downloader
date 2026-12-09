"""Root-jailed file manager operations inside the server's download directory."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
from typing import Any

from .library import VIDEO_EXTENSIONS, sanitize_segment

TEXT_EXTENSIONS = {
    '.srt', '.vtt', '.ass', '.ssa', '.txt', '.json', '.log', '.md', '.csv', '.nfo', '.xml', '.yml', '.yaml',
}
MAX_TEXT_BYTES = 4 * 1024 * 1024  # 4 MiB


def resolve_entry(root: Path, rel_path: str = '', *, must_exist: bool = True, allow_root: bool = False) -> Path:
    """Resolve a relative POSIX path strictly inside ``root`` (blocks ``..`` & symlink escapes)."""
    root_resolved = Path(root).resolve()
    raw = str(rel_path or '').strip().replace('\\', '/')
    if raw in {'', '.', '/'}:
        if allow_root:
            return root_resolved
        raise ValueError('Path is required')
    if raw.startswith('/') or '\x00' in raw:
        raise ValueError('Invalid relative path')
    parts = [p for p in raw.split('/') if p not in {'', '.'}]
    if not parts or any(p == '..' for p in parts):
        raise ValueError('Path traversal is not allowed')

    candidate = root_resolved.joinpath(*parts)
    resolved = candidate.resolve()
    if resolved != root_resolved and not resolved.is_relative_to(root_resolved):
        raise ValueError('Path escapes download root')
    if resolved == root_resolved and not allow_root:
        raise ValueError('Cannot target download root directly')
    if must_exist and not resolved.exists():
        raise FileNotFoundError(rel_path)
    return resolved


def _entry_kind(path: Path) -> str:
    if path.is_dir():
        return 'dir'
    ext = path.suffix.lower()
    if ext in VIDEO_EXTENSIONS:
        return 'video'
    if ext in TEXT_EXTENSIONS:
        return 'text'
    if ext in {'.jpg', '.jpeg', '.png', '.webp', '.gif'}:
        return 'image'
    return 'file'


def list_dir(root: Path, rel_path: str = '', *, show_hidden: bool = False) -> dict[str, Any]:
    """List immediate entries inside ``rel_path`` under ``root``."""
    root_resolved = Path(root).resolve()
    root_resolved.mkdir(parents=True, exist_ok=True)
    target = resolve_entry(root_resolved, rel_path, must_exist=True, allow_root=True)
    if not target.is_dir():
        raise ValueError('Target path is not a folder')

    rel_dir = '' if target == root_resolved else target.relative_to(root_resolved).as_posix()
    entries: list[dict[str, Any]] = []
    total_size = 0

    try:
        children = list(target.iterdir())
    except OSError as exc:
        raise ValueError(f'Cannot read folder: {exc}') from exc

    for child in children:
        name = child.name
        if not show_hidden and name.startswith('.'):
            continue
        try:
            resolved_child = child.resolve()
            if not resolved_child.is_relative_to(root_resolved):
                continue
            st = resolved_child.stat()
        except OSError:
            continue

        is_dir = resolved_child.is_dir()
        child_rel = child.relative_to(root_resolved).as_posix()
        item_count = 0
        if is_dir:
            try:
                item_count = sum(1 for c in resolved_child.iterdir() if show_hidden or not c.name.startswith('.'))
            except OSError:
                item_count = 0
        else:
            total_size += st.st_size

        entries.append({
            'name': name,
            'path': child_rel,
            'kind': _entry_kind(resolved_child),
            'is_dir': is_dir,
            'size': 0 if is_dir else st.st_size,
            'items': item_count,
            'mtime': int(st.st_mtime),
            'ext': '' if is_dir else child.suffix.lower().lstrip('.'),
        })

    entries.sort(key=lambda e: (not e['is_dir'], e['name'].lower()))
    usage = shutil.disk_usage(root_resolved)

    crumbs = [{'name': 'Root', 'path': ''}]
    if rel_dir:
        acc = ''
        for part in rel_dir.split('/'):
            acc = f'{acc}/{part}' if acc else part
            crumbs.append({'name': part, 'path': acc})

    return {
        'path': rel_dir,
        'crumbs': crumbs,
        'entries': entries,
        'total_entries': len(entries),
        'total_size': total_size,
        'disk_free_bytes': usage.free,
        'disk_total_bytes': usage.total,
    }


def make_dir(root: Path, parent_rel: str, name: str) -> dict[str, Any]:
    root_resolved = Path(root).resolve()
    parent = resolve_entry(root_resolved, parent_rel, must_exist=True, allow_root=True)
    if not parent.is_dir():
        raise ValueError('Parent path is not a folder')
    safe_name = sanitize_segment(name)
    if safe_name in {'', '.', '..'}:
        raise ValueError('Invalid folder name')
    dst = (parent / safe_name).resolve()
    if not dst.is_relative_to(root_resolved):
        raise ValueError('Folder escapes download root')
    if dst.exists():
        raise ValueError('A file or folder with that name already exists')
    dst.mkdir(parents=False, exist_ok=False)
    return {'path': dst.relative_to(root_resolved).as_posix(), 'name': dst.name}


def rename_or_move(
    root: Path,
    rel_path: str,
    *,
    new_name: str | None = None,
    dest_dir: str | None = None,
) -> dict[str, Any]:
    root_resolved = Path(root).resolve()
    src = resolve_entry(root_resolved, rel_path, must_exist=True, allow_root=False)
    target_parent = src.parent
    if dest_dir is not None:
        target_parent = resolve_entry(root_resolved, dest_dir, must_exist=True, allow_root=True)
        if not target_parent.is_dir():
            raise ValueError('Destination is not a folder')

    final_name = src.name
    if new_name is not None and str(new_name).strip():
        final_name = sanitize_segment(str(new_name).strip())
        if final_name in {'', '.', '..'}:
            raise ValueError('Invalid target name')

    dst = (target_parent / final_name).resolve()
    if not dst.is_relative_to(root_resolved):
        raise ValueError('Destination escapes download root')
    if src.is_dir() and (dst == src or dst.is_relative_to(src)):
        if dst != src:
            raise ValueError('Cannot move a folder inside itself')
    if dst == src:
        return {'path': src.relative_to(root_resolved).as_posix(), 'name': src.name}
    if dst.exists():
        raise ValueError('Destination already exists')

    shutil.move(str(src), str(dst))
    return {'path': dst.relative_to(root_resolved).as_posix(), 'name': dst.name}


def delete_entry(root: Path, rel_path: str) -> dict[str, Any]:
    root_resolved = Path(root).resolve()
    target = resolve_entry(root_resolved, rel_path, must_exist=True, allow_root=False)
    # Unlink symlinks directly instead of deleting their targets.
    raw_parts = [p for p in str(rel_path or '').strip().replace('\\', '/').split('/') if p not in {'', '.'}]
    candidate = root_resolved.joinpath(*raw_parts)
    if candidate.is_symlink():
        candidate.unlink()
    elif target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink()
    return {'deleted': rel_path}


def read_text_file(root: Path, rel_path: str) -> dict[str, Any]:
    root_resolved = Path(root).resolve()
    target = resolve_entry(root_resolved, rel_path, must_exist=True, allow_root=False)
    if not target.is_file():
        raise ValueError('Only regular files can be read')
    if target.suffix.lower() not in TEXT_EXTENSIONS:
        raise ValueError('Unsupported text file format')
    size = target.stat().st_size
    if size > MAX_TEXT_BYTES:
        raise ValueError('Text file is too large to open in browser (max 4 MiB)')
    content = target.read_text(encoding='utf-8', errors='replace')
    return {
        'path': target.relative_to(root_resolved).as_posix(),
        'name': target.name,
        'size': size,
        'content': content,
    }


def save_text_file(root: Path, rel_path: str, content: str) -> dict[str, Any]:
    if not isinstance(content, str):
        raise ValueError('File content must be text')
    encoded = content.encode('utf-8')
    if len(encoded) > MAX_TEXT_BYTES:
        raise ValueError('File content exceeds 4 MiB limit')
    root_resolved = Path(root).resolve()
    target = resolve_entry(root_resolved, rel_path, must_exist=True, allow_root=False)
    if not target.is_file() or target.suffix.lower() not in TEXT_EXTENSIONS:
        raise ValueError('Unsupported text file format')
    fd, tmp_name = tempfile.mkstemp(prefix='.fm_', suffix=target.suffix, dir=str(target.parent))
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(encoded)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        if os.path.exists(tmp_name):
            try:
                os.remove(tmp_name)
            except OSError:
                pass
        raise
    return {
        'path': target.relative_to(root_resolved).as_posix(),
        'size': len(encoded),
    }
