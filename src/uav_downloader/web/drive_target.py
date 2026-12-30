"""Where on Google Drive a file goes, and why rclone could not put it there.

A target is a folder path ('/Movies/Program', '/' = My Drive itself). Drive allows two folders
with the same name in one place, so the folder picker puts the ID of the chosen folder in front:

    {ID}/Movies/Program            the folder with that ID, shown as Movies/Program
    {ID}/Movies/Program//New/Set   New/Set inside it (made when the first file arrives)
"""
from __future__ import annotations

import re
from typing import Iterable

_ID = re.compile(r'\{([A-Za-z0-9_][A-Za-z0-9_-]{9,127})\}/')


def _names(path: str) -> list[str]:
    parts = [p for p in path.split('/') if p.strip()]
    if any(p.strip() in {'.', '..'} or len(p) > 255 or re.search(r'[\x00-\x1f\x7f]', p) for p in parts):
        raise ValueError('Invalid Google Drive folder')
    return parts


def split_target(target: str) -> tuple[str, list[str], list[str]]:
    """(folder ID or '', names down to that folder, names below it)."""
    target = str(target or '')
    found = _ID.match(target)
    if not found:
        return '', [], _names(target)
    above, _, below = target[found.end():].partition('//')
    return found.group(1), _names(above), _names(below)


def picked_target(value: object, dest: str) -> str:
    """A folder chosen for automatic exports, checked; '' = the default folder.

    A target without an ID gets '//' in front, so the later steps, which only pass the text on,
    can still tell that it was chosen on Drive (see is_picked).
    """
    # Two more than the 1,000 that can be typed: a saved target comes back here with its '//'.
    if not isinstance(value, str) or len(value) > 1002:
        raise ValueError('Invalid Google Drive folder')
    folder_id, _, below = split_target(value)
    if not value.strip() or dest not in {'gdrive', 'both'}:
        return ''
    target = value if folder_id else '//' + '/'.join(below)
    if len(target) > 1002:
        raise ValueError('Invalid Google Drive folder')
    return target


def is_picked(target: str) -> bool:
    """Chosen on Drive, so it says nothing about PikPak."""
    return str(target or '').startswith('//') or bool(split_target(target)[0])


def drive_parts(target: str) -> list[str]:
    """Folder names of a target, exactly as they are on Drive.

    Not sanitize_segment: Drive allows names like ``Q&A: 2024``, and changing one would
    send the file to a new folder beside the chosen one.
    """
    _, above, below = split_target(target)
    return above + below


def drive_label(target: str) -> str:
    """A target as text to show. Never fails: names listed on Drive can be longer than ours."""
    target = str(target or '')
    found = _ID.match(target)
    return '/'.join(p for p in target[found.end() if found else 0:].split('/') if p.strip())


def drive_join(target: str, *names: str) -> str:
    """The target ``names`` further down."""
    folder_id, above, below = split_target(target)
    below = below + [n for n in names if n]
    if not folder_id:
        return '/'.join(below)
    return f"{{{folder_id}}}/{'/'.join(above)}" + (f"//{'/'.join(below)}" if below else '')


def drive_args(remote: str, target: str) -> list[str]:
    """rclone arguments that address a target."""
    folder_id, _, below = split_target(target)
    return [f"{remote}:{'/'.join(below)}", *(['--drive-root-folder-id', folder_id] if folder_id else [])]


class DriveFileExists(ValueError):
    def __init__(self) -> None:
        super().__init__('A file with this name is already on Google Drive; it was not replaced')


_CHATTER = re.compile(r'^(?:\d{4}/\d\d/\d\d \d\d:\d\d:\d\d(?:\.\d+)?\s+)?(?:NOTICE|INFO|DEBUG)\s*:')
_HINTS = (
    (('empty token', 'invalid_grant', 'oauth2:', 'config reconnect', 'token expired', 'token has expired',
      "couldn't fetch token", "didn't find section in config file"),
     'Google Drive is no longer connected. Reconnect it on the server (rclone config reconnect)'),
    (("quota metric 'queries'", 'requests per minute', 'ratelimitexceeded', 'user rate limit'),
     'Google Drive is limiting requests right now. Try again later'),
    (('storagequotaexceeded', 'storage quota', 'quotaexceeded', 'quota exceeded'),
     'Google Drive is full or over its quota. Free some space, or try again later'),
    (('directory not found', 'file not found:', 'error 404'),
     'This Google Drive folder is no longer there. Choose the folder again'),
)


def drive_hint(lines: Iterable[str]) -> str:
    """What a known rclone failure means, or ''."""
    text = '\n'.join(line for line in lines if not _CHATTER.match(line.strip())).lower()
    return next((hint for needles, hint in _HINTS if any(n in text for n in needles)), '')


# Our own sentences only: the message can end with rclone's or PikPak's raw line, where a word
# like 'invalid' or 'login' may come from an error page shown for a moment.
_LASTING = ('google drive is no longer connected', 'google drive is full or over its quota',
            'google drive folder is no longer there', 'google drive folder is in the bin',
            'the file did not arrive', 'the file is gone', 'is not installed on this server', 'is not configured',
            'invalid google drive folder', 'invalid pikpak', 'not logged in')
# A sign-in that could not be renewed because the network was down is no lost sign-in.
_PASSING = ('i/o timeout', 'no such host', 'connection refused', 'connection reset', 'handshake timeout',
            'temporary failure', 'unexpected eof')


def worth_retry(exc: BaseException) -> bool:
    """Could the same upload work later without anybody changing something?"""
    if isinstance(exc, (DriveFileExists, FileNotFoundError, PermissionError)):
        return False
    text = str(exc).lower()
    return any(t in text for t in _PASSING) or not any(t in text for t in _LASTING)


def drive_reason(lines: list[str], code: int | None) -> str:
    """The end of a failed run's output, with what it means in front when that is known."""
    raw = lines[-1][:220] if lines else f'exit code {code}'
    hint = drive_hint(lines)
    return f'{hint} ({raw})' if hint else raw
