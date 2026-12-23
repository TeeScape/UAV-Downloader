"""Thai needs an LLM translator: say so before hours of recognition, not after."""
import pytest

from uav_downloader.subtitles import engine
from uav_downloader.subtitles.settings import TranslationSettings
from uav_downloader.web.library import LibrarySubtitleRunner, TranslationLlmStore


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
