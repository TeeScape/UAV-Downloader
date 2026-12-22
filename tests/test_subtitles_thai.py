import os
from types import SimpleNamespace

import pytest

from uav_downloader.apps import watch as watch_app
from uav_downloader.core import config
from uav_downloader.i18n import locales
from uav_downloader.subtitles import engine
from uav_downloader.subtitles.llm import LlmTranslationResult


def test_thai_subtitle_mode_and_paths(tmp_path):
    for raw in ("th", "TH", "thai", "th-TH", "th-th"):
        assert engine.normalize_subtitle_mode(raw) == "th"
    assert engine.subtitle_languages("th") == ("th",)
    assert engine.subtitle_languages("all") == ("ja", "en", "zh-TW")
    assert "th" in config.VALID_SUBTITLE_PREFS
    assert watch_app.normalize_subtitle_mode("th") == "th"

    video = tmp_path / "sample.mp4"
    paths = engine.subtitle_paths(str(video))
    assert paths["th"].endswith("sample.th.srt")


def test_thai_locale_keys_present():
    for lang, table in locales.STRINGS.items():
        assert "subtitle_th" in table, f"missing subtitle_th in {lang}"
        assert "subtitle_stage_translate_th" in table, (
            f"missing subtitle_stage_translate_th in {lang}"
        )


def test_thai_local_provider_raises_clear_error():
    with pytest.raises(engine.SubtitleError, match="LLM translation provider"):
        engine.translate_cues(["こんにちは。"], "ja", "th", "translate_th")


def test_thai_api_translation_and_punctuation(monkeypatch):
    captured = {}

    def fake_translate_llm_cues(cues, settings, **kwargs):
        captured["cues"] = list(cues)
        captured["target_language"] = kwargs["target_language"]
        return LlmTranslationResult(
            translations=("สวัสดี", "โอเคไหม"),
            provider=settings.provider,
            model=settings.model,
            cue_count=len(cues),
            batch_count=1,
        )

    monkeypatch.setattr(
        "uav_downloader.subtitles.llm.translate_cues",
        fake_translate_llm_cues,
    )
    monkeypatch.setattr(engine, "_translation_memory_lookup", lambda *a, **kw: {})
    monkeypatch.setattr(engine, "_translation_memory_store", lambda *a, **kw: None)

    profile = SimpleNamespace(
        uses_api=True,
        provider="openai",
        model="gpt-test",
        base_url="https://api.openai.com/v1",
        api_key="sk-test",
    )
    with engine._translation_profile_scope(profile):
        out = engine.translate_cues(
            ["こんにちは。", "大丈夫ですか？"],
            "ja",
            "th",
            "translate_th",
        )

    assert captured["target_language"] == "Thai"
    # Period should not be appended to Thai; question mark should be preserved.
    assert out == ["สวัสดี", "โอเคไหม?"]


def test_generate_subtitles_thai_writes_srt_and_provenance(monkeypatch, tmp_path):
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake-mp4")
    ja_srt = tmp_path / "clip.ja.srt"
    ja_srt.write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nこんにちは。\n",
        encoding="utf-8",
    )

    profile = SimpleNamespace(
        uses_api=True,
        provider="gemini",
        model="gemini-test",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        api_key="test-key",
    )
    monkeypatch.setattr(engine, "_selected_translation_profile", lambda: profile)
    monkeypatch.setattr(
        engine,
        "_translation_signature",
        lambda _p: "api:gemini:gemini-test",
    )
    monkeypatch.setattr(engine, "_translation_memory_lookup", lambda *a, **kw: {})
    monkeypatch.setattr(engine, "_translation_memory_store", lambda *a, **kw: None)

    def fake_translate_llm_cues(cues, settings, **kwargs):
        return LlmTranslationResult(
            translations=("สวัสดี",),
            provider=settings.provider,
            model=settings.model,
            cue_count=len(cues),
            batch_count=1,
        )

    monkeypatch.setattr(
        "uav_downloader.subtitles.llm.translate_cues",
        fake_translate_llm_cues,
    )

    result = engine.generate_subtitles(str(video), mode="th")
    th_srt = tmp_path / "clip.th.srt"
    assert str(th_srt) in result.generated
    assert os.path.isfile(th_srt)
    content = th_srt.read_text(encoding="utf-8")
    assert "สวัสดี" in content

    manifest = engine._load_subtitle_provenance(
        engine._subtitle_provenance_path(str(video))
    )
    assert "th" in manifest["tracks"]


def test_macos_system_whisper_cli_prepare_and_run(monkeypatch, tmp_path):
    monkeypatch.setattr(engine.os, "name", "posix")
    monkeypatch.setattr(engine.shutil, "which", lambda cmd: "/usr/local/bin/whisper" if cmd == "whisper" else None)
    monkeypatch.setenv("UAV_WHISPER_MODEL", "tiny")

    exe, model, vad = engine._prepare_runtime(None, None)
    assert exe == "/usr/local/bin/whisper"
    assert model == "tiny"
    assert vad == ""

    wav = tmp_path / "audio.wav"
    wav.write_bytes(b"RIFF")
    log = tmp_path / "process.log"
    out_base = tmp_path / "japanese"

    class FakeProc:
        returncode = 0

        def poll(self):
            return 0

    def fake_popen(cmd, stdout=None, stderr=None):
        assert cmd[0] == "/usr/local/bin/whisper"
        assert "--model" in cmd and "tiny" in cmd
        (tmp_path / "audio.srt").write_text(
            "1\n00:00:00,000 --> 00:00:01,500\nこんにちは。\n",
            encoding="utf-8",
        )
        return FakeProc()

    monkeypatch.setattr(engine.subprocess, "Popen", fake_popen)
    produced = engine._run_recognition(
        engine.recognition_profile(),
        exe,
        model,
        vad,
        str(wav),
        str(out_base),
        str(log),
        None,
    )
    assert produced == str(out_base) + ".srt"
    assert "こんにちは。" in open(produced, encoding="utf-8").read()


def _stub_thai_job(monkeypatch, texts=("สวัสดี",)):
    """Replace the provider call; tests supply .ja.srt so nothing is transcribed."""
    calls = []

    def fake_translate_llm_cues(cues, settings, **kwargs):
        calls.append(settings.provider)
        return LlmTranslationResult(
            translations=texts, provider=settings.provider,
            model=settings.model, cue_count=len(cues), batch_count=1)

    monkeypatch.setattr(
        "uav_downloader.subtitles.llm.translate_cues", fake_translate_llm_cues)
    monkeypatch.setattr(engine, "_translation_memory_lookup", lambda *a, **kw: {})
    monkeypatch.setattr(engine, "_translation_memory_store", lambda *a, **kw: None)
    return calls


def _groq_profile(monkeypatch, tmp_path):
    from uav_downloader.web.library import TranslationLlmStore

    monkeypatch.setattr(engine, "groq_api_key", lambda: "test-key")
    return TranslationLlmStore(tmp_path / "state").build_profile("groq")


def test_groq_translator_from_web_settings_reaches_the_provider(monkeypatch, tmp_path):
    """Groq was offered in Settings but the engine rejected it on every job."""
    calls = _stub_thai_job(monkeypatch)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"video")
    (tmp_path / "clip.ja.srt").write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nこんにちは。\n", encoding="utf-8")

    with engine._translation_profile_scope(_groq_profile(monkeypatch, tmp_path)):
        result = engine.generate_subtitles(str(video), mode="th")

    assert calls == ["groq"]
    assert result.generated == (str(tmp_path / "clip.th.srt"),)


def test_engine_and_llm_agree_on_every_provider_endpoint():
    from uav_downloader.subtitles import llm

    for provider in sorted(llm.SUPPORTED_PROVIDERS):
        base_url = {
            "openai": "https://api.openai.com/v1",
            "groq": "https://api.groq.com/openai/v1",
            "anthropic": "https://api.anthropic.com/v1",
            "gemini": "https://generativelanguage.googleapis.com/v1beta",
        }.get(provider, "https://llm.example.test/v1")
        settings = llm.LlmTranslationSettings(
            provider=provider, model="some-model", base_url=base_url)
        assert (engine._translation_api_endpoint(settings)
                == llm._provider_endpoint(settings)), provider


def test_subtitles_for_a_name_near_the_filesystem_limit(monkeypatch, tmp_path):
    """The .srt fits in 255 bytes, but names derived from it used not to."""
    _stub_thai_job(monkeypatch)
    video = tmp_path / ("a" * 245 + ".mp4")
    video.write_bytes(b"video")
    ja, th = (tmp_path / ("a" * 245 + f".{lang}.srt") for lang in ("ja", "th"))
    ja.write_text("1\n00:00:00,000 --> 00:00:01,000\nこんにちは。\n", encoding="utf-8")
    profile = _groq_profile(monkeypatch, tmp_path)

    with engine._translation_profile_scope(profile):
        first = engine.generate_subtitles(str(video), mode="th")
        second = engine.generate_subtitles(str(video), mode="th")

    assert first.generated == (str(th),)
    assert "สวัสดี" in th.read_text(encoding="utf-8")
    # The hashed provenance name is found again, so nothing is redone.
    assert second.generated == ()
    provenance = os.path.basename(engine._subtitle_provenance_path(str(video)))
    assert provenance.startswith(".uav-") and (tmp_path / provenance).is_file()
    assert not list(tmp_path.glob("*.tmp")) + list(tmp_path.glob(".*.tmp"))


def test_name_too_long_for_subtitles_fails_before_recognition(monkeypatch, tmp_path):
    video = tmp_path / ("a" * 250 + ".mp4")
    video.write_bytes(b"video")
    monkeypatch.setattr(
        engine, "recognition_profile",
        lambda *a, **kw: pytest.fail("recognition must not start"))

    with pytest.raises(engine.SubtitleError, match="name is too long"):
        engine.generate_subtitles(str(video), mode="th")


def test_normal_names_keep_the_visible_provenance_file(tmp_path):
    assert engine._subtitle_provenance_path(str(tmp_path / "clip.mp4")) == str(
        tmp_path / "clip.uav-subtitles.json")
