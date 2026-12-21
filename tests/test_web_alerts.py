"""Alerts that must not get lost: webhook retries/health, queue halt, restart loop."""
import io
import logging
import urllib.error

import pytest

from uav_downloader.web import notify as notify_mod
from uav_downloader.web import queue as queue_mod
from uav_downloader.web import restarts
from uav_downloader.web.queue import QueueManager

FAKE_TG = "123456789:" + "AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsawabc"


def _http_error(code):
    return urllib.error.HTTPError("https://discord.com/x", code, "err", {}, io.BytesIO(b""))


@pytest.fixture
def notifier(tmp_path, monkeypatch):
    monkeypatch.setattr(notify_mod, "_check_public_host", lambda *a, **k: None)
    n = notify_mod.WebhookNotifier(tmp_path)
    n._config.update(enabled=True, discord_url="https://discord.com/api/webhooks/1/abc")
    n._sleep = lambda _s: None
    return n


def test_transient_failures_are_retried_then_delivered(notifier, monkeypatch):
    calls = []

    def post(url, payload, timeout=10.0):
        calls.append(url)
        if len(calls) < 3:
            raise _http_error(503) if len(calls) == 1 else TimeoutError("slow")

    monkeypatch.setattr(notify_mod, "_post_json", post)
    assert notifier._deliver_sync("failed", "Convert failed") == ["discord"]
    assert len(calls) == 3
    d = notifier.get_public_config()["delivery"]
    assert d["last_ok_at"] > 0 and d["failed_total"] == 0 and d["last_error"] == ""


def test_permanent_failure_is_not_retried_and_is_recorded(notifier, monkeypatch, caplog):
    calls = []

    def post(url, payload, timeout=10.0):
        calls.append(url)
        raise _http_error(404)

    monkeypatch.setattr(notify_mod, "_post_json", post)
    monkeypatch.setattr(logging.getLogger("uav_downloader"), "propagate", True)
    with caplog.at_level(logging.WARNING, logger="uav_downloader"):
        assert notifier._deliver_sync("failed", "Convert failed") == []
    assert len(calls) == 1
    d = notifier.get_public_config()["delivery"]
    assert d["failed_total"] == 1 and "404" in d["last_error"] and d["last_error_at"] > 0
    assert any("not delivered" in r.getMessage() for r in caplog.records)


def test_delivery_error_never_shows_the_telegram_token(notifier, monkeypatch):
    notifier._config.update(discord_url="", telegram_bot_token=FAKE_TG, telegram_chat_id="42")

    def post(url, payload, timeout=10.0):
        raise OSError(f"connection reset talking to {url}")

    monkeypatch.setattr(notify_mod, "_post_json", post)
    notifier._deliver_sync("failed", "x")
    assert "AAHdqTcv" not in notifier.get_public_config()["delivery"]["last_error"]


def test_settings_test_send_does_not_wait_on_retries(notifier, monkeypatch):
    calls = []

    def post(url, payload, timeout=10.0):
        calls.append(url)
        raise _http_error(503)

    monkeypatch.setattr(notify_mod, "_post_json", post)
    with pytest.raises(ValueError):
        notifier.send_test()
    assert len(calls) == 1


def test_queue_halt_alerts_once_until_resumed(tmp_path, monkeypatch):
    alerts = []
    q = QueueManager(tmp_path / "dl", tmp_path / "st", runner=lambda *a: True, autostart=False,
                     on_halt=lambda: alerts.append(1))
    real_replace = queue_mod.os.replace

    def broken(*_a, **_k):
        raise OSError("disk gone")

    try:
        monkeypatch.setattr(queue_mod.os, "replace", broken)
        for _ in range(2):
            with pytest.raises(OSError):
                q.add([{"url": "https://jable.tv/videos/test-123/"}])
        assert q.snapshot()["halted"] is True
        assert alerts == [1]  # second failure while already halted: no repeat alert
        monkeypatch.setattr(queue_mod.os, "replace", real_replace)
        q.resume()
        q._mark_halted()
        assert alerts == [1, 1]  # a new halt after resume alerts again
    finally:
        monkeypatch.setattr(queue_mod.os, "replace", real_replace)
        q.close()


def test_halt_alert_failure_does_not_break_the_queue(tmp_path):
    def boom():
        raise RuntimeError("webhook down")

    q = QueueManager(tmp_path / "dl", tmp_path / "st", runner=lambda *a: True, autostart=False,
                     on_halt=boom)
    try:
        q._mark_halted()
        assert q.snapshot()["halted"] is True
    finally:
        q.close()


def test_restart_loop_alerts_once_per_window(tmp_path):
    t0 = 1_000_000.0
    results = [restarts.record_start(tmp_path, now=t0 + i * 60) for i in range(6)]
    assert [r[0] for r in results] == [1, 2, 3, 4, 5, 6]
    assert [r[1] for r in results] == [False, False, False, True, False, False]
    # Normal restarts spread out never alert; a new loop after the window does.
    late = t0 + 3 * restarts.RESTART_WINDOW_SECONDS
    assert restarts.record_start(tmp_path, now=late) == (1, False)
    again = [restarts.record_start(tmp_path, now=late + i)[1] for i in range(1, 4)]
    assert again == [False, False, True]


def test_restart_record_survives_corrupt_file(tmp_path):
    (tmp_path / "starts.json").write_text("{not json", encoding="utf-8")
    assert restarts.record_start(tmp_path, now=5.0) == (1, False)
