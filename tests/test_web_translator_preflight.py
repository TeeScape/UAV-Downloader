"""Thai needs an LLM translator: say so before hours of recognition, not after."""
import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from uav_downloader.subtitles import engine
from uav_downloader.subtitles.settings import TranslationSettings
from uav_downloader.web import pikpak, watch
from uav_downloader.web.library import LibrarySubtitleRunner, TranslationLlmStore
from uav_downloader.web.queue import QueueManager
from uav_downloader.web.server import make_server

TOKEN = "test-only-Z9k2W5m8P3r6D1v4J7x0N2c5"
VIDEO = "https://jable.tv/videos/test-123/"
LISTING = "https://jable.tv/models/someone/"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    for name in ("OPENAI_API_KEY", "UAV_TRANSLATION_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(engine, "groq_api_key", lambda: "")
    root = tmp_path / "dl"
    root.mkdir()
    (root / "clip.mp4").write_bytes(b"video")
    store = TranslationLlmStore(tmp_path / "state")
    return LibrarySubtitleRunner(root, translator_store=store), store, root


def test_thai_without_translator_is_rejected_at_once(setup):
    runner, _, _ = setup
    for choice in ("auto", "local"):
        with pytest.raises(ValueError, match="cannot write Thai.*Settings"):
            runner.require_translator("clip.mp4", "th", choice)
    with pytest.raises(ValueError, match="OpenAI API key is not configured"):
        runner.require_translator("clip.mp4", "th", "openai")


def test_saved_groq_key_is_mentioned_and_usable(setup, monkeypatch):
    runner, store, _ = setup
    monkeypatch.setattr(engine, "groq_api_key", lambda: "gsk_test")
    with pytest.raises(ValueError, match="Groq key is already saved") as err:
        runner.require_translator("clip.mp4", "th")
    assert "gsk_test" not in str(err.value)
    runner.require_translator("clip.mp4", "th", "groq")
    store.update(provider="groq")
    runner.require_translator("clip.mp4", "th")


def test_other_languages_and_existing_thai_tracks_pass(setup):
    runner, _, root = setup
    for mode in ("ja", "en", "zh", "all"):
        runner.require_translator("clip.mp4", mode)
    (root / "clip.th.srt").write_text("1\n", encoding="utf-8")
    runner.require_translator("clip.mp4", "th")


def test_path_outside_the_library_is_still_refused(setup):
    runner, _, _ = setup
    with pytest.raises(Exception, match="(?i)path|outside|escape|invalid"):
        runner.require_translator("../secret.mp4", "th")


def test_engine_stops_before_recognition(setup, monkeypatch):
    _, _, root = setup
    monkeypatch.setattr(engine, "_prepare_runtime", lambda *a, **k: pytest.fail("recognition must not start"))
    with engine._translation_profile_scope(TranslationSettings(provider="local")):
        with pytest.raises(engine.SubtitleError, match="require an LLM"):
            engine.generate_subtitles(str(root / "clip.mp4"), mode="th")


def test_name_too_long_for_a_thai_track_still_gets_the_translator_hint(setup):
    runner, _, root = setup
    name = "a" * 250 + ".mp4"  # valid itself, but name + ".th.srt" is over the limit
    (root / name).write_bytes(b"video")
    with pytest.raises(ValueError, match="cannot write Thai"):
        runner.require_translator(name, "th")


@pytest.fixture
def web(tmp_path, monkeypatch):
    for name in ("OPENAI_API_KEY", "UAV_TRANSLATION_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(engine, "groq_api_key", lambda: "")
    monkeypatch.setattr(watch, "default_fetcher", lambda url, site: [])
    pulls = []
    monkeypatch.setattr(pikpak.PikPakPullRunner, "enqueue", lambda self, file_id, **kw: pulls.append(kw) or {})
    q = QueueManager(tmp_path / "downloads", tmp_path / "state", autostart=False)
    server = make_server("127.0.0.1", 0, TOKEN, q)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def post(path, data):
        req = Request(f"http://127.0.0.1:{server.server_port}{path}", data=json.dumps(data).encode(),
                      headers={"Content-Type": "application/json", "Authorization": "Bearer " + TOKEN})
        try:
            response = urlopen(req, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            return response.status, json.loads(response.read())

    def use_groq(on=True):
        monkeypatch.setattr(engine, "groq_api_key", lambda: "gsk_test" if on else "")
        TranslationLlmStore(tmp_path / "state").update(provider="groq" if on else "local")

    yield post, q, pulls, use_groq
    server.shutdown()
    server.server_close()
    q.close()


def test_thai_download_is_refused_before_it_is_queued(web):
    post, q, _, use_groq = web
    jobs = [{"url": VIDEO, "subtitle_mode": "th"}]
    status, body = post("/api/queue", {"jobs": jobs})
    assert status == 400 and "cannot write Thai" in body["error"] and "Subtitles to None" in body["error"]
    assert not q.snapshot()["jobs"]
    use_groq()
    assert post("/api/queue", {"jobs": jobs})[0] == 201


def test_other_download_languages_need_no_translator(web):
    post, _, _, _ = web
    assert post("/api/queue", {"jobs": [{"url": VIDEO, "subtitle_mode": "ja"}]})[0] == 201
    assert post("/api/queue", {"jobs": "nope"})[0] == 400


def test_watch_refuses_new_thai_but_keeps_existing_ones_editable(web):
    post, _, _, use_groq = web
    status, body = post("/api/watch/add", {"url": LISTING, "subtitle_mode": "th"})
    assert status == 400 and "cannot write Thai" in body["error"]
    status, body = post("/api/watch/add", {"url": LISTING})
    assert status == 200
    ident = body["watches"][0]["id"]
    to_thai = {"id": ident, "settings": {"subtitle_mode": "th"}}
    assert post("/api/watch/update", to_thai)[0] == 400
    use_groq()
    assert post("/api/watch/update", to_thai)[0] == 200
    use_groq(False)  # the edit form resends the mode: renaming must still work
    renamed = {"id": ident, "settings": {"subtitle_mode": "th", "label": "Renamed"}}
    assert post("/api/watch/update", renamed)[0] == 200


def test_pikpak_pull_refuses_thai_but_not_a_direct_drive_copy(web):
    post, _, pulls, _ = web
    for payload in ({"id": "vid_1", "subtitle_mode": "th"}, {"id": "vid_1"}):
        status, body = post("/api/pikpak/pull", payload)
        assert status == 400 and "cannot write Thai" in body["error"]
    assert not pulls
    assert post("/api/pikpak/pull", {"id": "vid_1", "direct_gdrive": True})[0] == 202
    assert post("/api/pikpak/pull", {"id": "vid_1", "subtitle_mode": "none"})[0] == 202
    assert len(pulls) == 2
