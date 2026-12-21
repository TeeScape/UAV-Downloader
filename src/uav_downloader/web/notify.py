"""Lightweight webhook notifications (Telegram / Discord / generic HTTPS) for background jobs."""
from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path
import socket
import threading
import time
from typing import Any
import urllib.error
from urllib.parse import urlsplit
import urllib.request

from .errors import get_logger, redact

_log = get_logger('web.notify')

# Waits between attempts for one destination (so up to 3 tries). Network errors,
# timeouts, HTTP 408/429 and 5xx are retried; other 4xx and policy errors are not.
RETRY_DELAYS: tuple[float, ...] = (2.0, 10.0)


def _retryable(exc: BaseException) -> bool:
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (408, 429) or exc.code >= 500
    if isinstance(exc, ValueError):  # redirect / private host / bad URL: retrying cannot help
        return False
    return isinstance(exc, (OSError, TimeoutError))


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError(f'Webhook redirects are not allowed (HTTP {code})')


def _validate_https_url(url: str) -> str:
    text = str(url or '').strip()
    if not text:
        return ''
    parsed = urlsplit(text)
    host = (parsed.hostname or '').strip().lower()
    if parsed.scheme != 'https' or not host or parsed.username or parsed.password:
        raise ValueError('Webhook URL must start with https://')
    if host in {'localhost', 'localhost.localdomain', '0.0.0.0'} or host.endswith('.local'):
        raise ValueError('Webhook URL cannot target localhost')
    if host.endswith('.localhost') or host.rstrip('.') in {'localhost', 'localhost.localdomain'}:
        raise ValueError('Webhook URL cannot target localhost')
    _check_public_host(host, resolve_errors_ok=True)
    return text


def _check_public_host(host: str, *, resolve_errors_ok: bool) -> None:
    """Reject hosts whose addresses are not public, after resolving the name.

    Resolving catches '127.1', '2130706433', '0x7f000001' and DNS names that
    point at private ranges, which a literal ipaddress parse lets through.
    """
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except (OSError, UnicodeError):
        if resolve_errors_ok:
            return  # cannot tell now; checked again right before sending
        raise ValueError('Webhook host cannot be resolved')
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split('%', 1)[0])
        except ValueError:
            raise ValueError('Webhook URL cannot target private or local IP addresses')
        if getattr(ip, 'ipv4_mapped', None):
            ip = ip.ipv4_mapped
        if not ip.is_global:
            raise ValueError('Webhook URL cannot target private or local IP addresses')


def _mask_url(url: str) -> str:
    """Webhook URLs carry their secret token in the path: show host + tail only."""
    if not url:
        return ''
    parts = urlsplit(url)
    return f'{parts.scheme}://{parts.netloc}/\u2022\u2022\u2022\u2022{url[-4:]}'


def _unmask(value: Any, current: str) -> str:
    """Keep the stored URL when the client sends back the masked form (or nothing)."""
    if value is None:
        return current
    text = str(value).strip()
    if current and text == _mask_url(current):
        return current
    return text


class WebhookNotifier:
    """Persisted webhook configuration + async fire-and-forget notifier."""

    def __init__(self, state_dir: Path):
        self.path = Path(state_dir) / 'notify.json'
        self._lock = threading.RLock()
        self._config: dict[str, Any] = {
            'enabled': False,
            'discord_url': '',
            'telegram_bot_token': '',
            'telegram_chat_id': '',
            'generic_url': '',
        }
        # Delivery health, in memory only: shown in Settings so a dead webhook is visible.
        self._delivery: dict[str, Any] = {'last_ok_at': 0, 'last_error': '', 'last_error_at': 0,
                                          'failed_total': 0}
        self._sleep = time.sleep
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                with self._lock:
                    for key in self._config:
                        if key in raw:
                            self._config[key] = raw[key]
        except Exception:
            pass

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self._config, indent=2), encoding='utf-8')
        if os.name != 'nt':
            os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    def get_public_config(self) -> dict[str, Any]:
        with self._lock:
            tok = str(self._config.get('telegram_bot_token') or '')
            return {
                'enabled': bool(self._config.get('enabled')),
                'discord_url': _mask_url(str(self._config.get('discord_url') or '')),
                'telegram_chat_id': str(self._config.get('telegram_chat_id') or ''),
                'telegram_configured': bool(tok and self._config.get('telegram_chat_id')),
                'generic_url': _mask_url(str(self._config.get('generic_url') or '')),
                'delivery': dict(self._delivery),
            }

    def _send(self, channel: str, url: str, payload: dict[str, Any], *, retries: bool) -> None:
        delays = RETRY_DELAYS if retries else ()
        for attempt in range(len(delays) + 1):
            try:
                _post_json(url, payload)
                return
            except Exception as exc:
                if attempt >= len(delays) or not _retryable(exc):
                    raise
                _log.info('%s webhook attempt %d failed (%s); retrying', channel, attempt + 1,
                          type(exc).__name__)
                self._sleep(delays[attempt])

    def _record(self, sent: list[str], errors: list[str], title: str) -> None:
        now = int(time.time())
        with self._lock:
            if sent:
                self._delivery['last_ok_at'] = now
            if errors:
                self._delivery['last_error'] = redact('; '.join(errors), limit=300)
                self._delivery['last_error_at'] = now
                self._delivery['failed_total'] += len(errors)
        if errors:
            _log.warning('Alert "%s" not delivered to: %s', redact(title, limit=120),
                         redact('; '.join(errors), paths=False, limit=1000))

    def update(self, data: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError('Expected JSON object')
        with self._lock:
            enabled = bool(data.get('enabled', self._config['enabled']))
            discord = _validate_https_url(_unmask(data.get('discord_url'), self._config['discord_url']))
            generic = _validate_https_url(_unmask(data.get('generic_url'), self._config['generic_url']))
            tg_chat = str(data.get('telegram_chat_id', self._config['telegram_chat_id']) or '').strip()
            tg_tok = self._config['telegram_bot_token']
            if 'telegram_bot_token' in data:
                new_tok = str(data.get('telegram_bot_token') or '').strip()
                if new_tok == '__CLEAR__':
                    tg_tok = ''
                elif new_tok:
                    tg_tok = new_tok
            self._config.update({
                'enabled': enabled,
                'discord_url': discord,
                'telegram_bot_token': tg_tok,
                'telegram_chat_id': tg_chat,
                'generic_url': generic,
            })
            self._save()
            return self.get_public_config()

    def _deliver_sync(self, event: str, title: str, detail: str = '', *, force: bool = False) -> list[str]:
        with self._lock:
            cfg = dict(self._config)
        if not force and not cfg.get('enabled'):
            return []
        icon = '✅' if event == 'completed' else ('❌' if event in ('failed', 'queue_halted', 'restart_loop') else '🔔')
        message = f'{icon} {title}' + (f'\n{detail}' if detail else '')
        sent: list[str] = []
        errors: list[str] = []

        retries = not force  # a Settings test should answer at once
        if cfg.get('discord_url'):
            try:
                self._send('discord', cfg['discord_url'], {'content': message}, retries=retries)
                sent.append('discord')
            except Exception as exc:
                errors.append(f'discord: {exc}')

        if cfg.get('telegram_bot_token') and cfg.get('telegram_chat_id'):
            try:
                tg_url = f"https://api.telegram.org/bot{cfg['telegram_bot_token']}/sendMessage"
                self._send('telegram', tg_url, {'chat_id': cfg['telegram_chat_id'], 'text': message},
                           retries=retries)
                sent.append('telegram')
            except Exception as exc:
                safe_msg = str(exc).replace(str(cfg['telegram_bot_token']), '***')
                errors.append(f'telegram: {safe_msg}')

        if cfg.get('generic_url'):
            try:
                self._send('webhook', cfg['generic_url'], {
                    'event': event,
                    'title': title,
                    'detail': detail,
                    'message': message,
                }, retries=retries)
                sent.append('webhook')
            except Exception as exc:
                errors.append(f'webhook: {exc}')

        self._record(sent, errors, title)
        if force and not sent:
            if errors:
                raise ValueError('; '.join(errors))
            raise ValueError('No webhook destination configured')
        return sent

    def notify(self, event: str, title: str, detail: str = '') -> None:
        with self._lock:
            if not self._config.get('enabled'):
                return
        threading.Thread(
            target=self._deliver_sync,
            args=(event, title, detail),
            daemon=True,
            name='uav-web-notify',
        ).start()

    def send_test(self) -> list[str]:
        return self._deliver_sync(
            'test',
            'UAV Downloader Web — Test Notification',
            'Webhook notifications are configured and working.',
            force=True,
        )


def _post_json(url: str, payload: dict[str, Any], timeout: float = 10.0) -> None:
    _check_public_host((urlsplit(url).hostname or '').lower(), resolve_errors_ok=False)
    raw = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        url,
        data=raw,
        headers={
            'Content-Type': 'application/json',
            'User-Agent': 'UAV-Downloader-Web/1.0',
        },
        method='POST',
    )
    opener = urllib.request.build_opener(_NoRedirectHandler())
    with opener.open(req, timeout=timeout) as resp:
        if resp.status >= 400:
            raise ValueError(f'HTTP {resp.status}')
