"""Unit tests for resolver.resolve() — pure function, no HA imports."""

from __future__ import annotations

import pytest
import resolver

# Mirrors ElevenLabsTTSProvider.default_options in tts.py — the values
# don't have to be identical to production, just internally consistent
# so the tests exercise the merging logic against a known baseline.
DEFAULTS = {
    "voice": "default_voice_id",
    "model_id": "eleven_multilingual_v2",
    "stability": 0.5,
    "similarity_boost": 0.75,
    "style": 0.0,
    "speed": 1.0,
    "use_speaker_boost": True,
    "apply_text_normalization": "auto",
}


def test_no_profile_no_options_uses_defaults_with_pipeline_language() -> None:
    result = resolver.resolve(
        options={},
        voice_profiles={},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.voice_id == "default_voice_id"
    assert result.model_id == "eleven_multilingual_v2"
    assert result.voice_settings.stability == 0.5
    assert result.voice_settings.similarity_boost == 0.75
    assert result.voice_settings.style == 0.0
    assert result.voice_settings.speed == 1.0
    assert result.voice_settings.use_speaker_boost is True
    assert result.apply_text_normalization == "auto"
    assert result.language_code == "en"
    assert result.use_request_ids is True  # multilingual_v2 supports it
    assert result.profile_name is None


# Shared sample profile used across multiple tests.
NARRATOR_SV = {
    "voice": "sv_voice_id",
    "model_id": "eleven_multilingual_v2",
    "stability": 0.7,
    "similarity_boost": 0.8,
    "style": 0.1,
    "speed": 1.2,
    "use_speaker_boost": True,
    "apply_text_normalization": "on",
    "language": "sv",
}


def test_explicit_voice_profile_uses_profile_settings() -> None:
    result = resolver.resolve(
        options={"voice_profile": "NarratorSv"},
        voice_profiles={"NarratorSv": NARRATOR_SV},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.voice_id == "sv_voice_id"
    assert result.voice_settings.stability == 0.7
    assert result.voice_settings.speed == 1.2
    assert result.apply_text_normalization == "on"
    assert result.profile_name == "NarratorSv"


def test_options_voice_matching_profile_name_uses_profile_settings() -> None:
    """Assist pipeline passes the selected profile through as options['voice']."""
    result = resolver.resolve(
        options={"voice": "NarratorSv"},
        voice_profiles={"NarratorSv": NARRATOR_SV},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.voice_id == "sv_voice_id"
    assert result.profile_name == "NarratorSv"


def test_options_voice_not_matching_profile_falls_through_to_raw_id() -> None:
    """When options['voice'] is a raw voice ID (no profile match), it
    overrides the default voice ID and we skip the profile branch."""
    result = resolver.resolve(
        options={"voice": "raw_voice_from_assist"},
        voice_profiles={"NarratorSv": NARRATOR_SV},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.voice_id == "raw_voice_from_assist"
    assert result.profile_name is None
    # Other fields still come from DEFAULTS
    assert result.voice_settings.stability == 0.5


def test_per_call_language_wins_over_profile_and_pipeline() -> None:
    result = resolver.resolve(
        options={"voice_profile": "NarratorSv", "language": "de"},
        voice_profiles={"NarratorSv": NARRATOR_SV},  # profile lang = "sv"
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.language_code == "de"


def test_profile_language_wins_over_pipeline_when_no_per_call() -> None:
    result = resolver.resolve(
        options={"voice_profile": "NarratorSv"},
        voice_profiles={"NarratorSv": NARRATOR_SV},  # profile lang = "sv"
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.language_code == "sv"


def test_pipeline_language_used_when_nothing_else_set() -> None:
    result = resolver.resolve(
        options={},
        voice_profiles={},
        default_options=DEFAULTS,
        pipeline_language="fi",
    )
    assert result.language_code == "fi"


def test_per_call_language_auto_collapses_to_none() -> None:
    result = resolver.resolve(
        options={"language": "auto"},
        voice_profiles={},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.language_code is None


def test_profile_language_auto_collapses_to_none() -> None:
    auto_profile = {**NARRATOR_SV, "language": "auto"}
    result = resolver.resolve(
        options={"voice_profile": "Auto"},
        voice_profiles={"Auto": auto_profile},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.language_code is None


def test_profile_empty_string_language_falls_through_to_pipeline() -> None:
    """Empty string at the profile level is the 'no override' sentinel
    used by config_flow.py — it means 'pass through pipeline language',
    NOT 'omit language_code'."""
    no_override_profile = {**NARRATOR_SV, "language": ""}
    result = resolver.resolve(
        options={"voice_profile": "NoOverride"},
        voice_profiles={"NoOverride": no_override_profile},
        default_options=DEFAULTS,
        pipeline_language="fr",
    )
    assert result.language_code == "fr"


def test_use_request_ids_true_for_multilingual_v2() -> None:
    result = resolver.resolve(
        options={},
        voice_profiles={},
        default_options=DEFAULTS,  # model_id = eleven_multilingual_v2
        pipeline_language="en",
    )
    assert result.use_request_ids is True


def test_use_request_ids_false_for_excluded_model() -> None:
    """eleven_v3 is the only currently-excluded model. The resolver must
    handle it defensively even though our profile dropdown never offers
    it — future ElevenLabs models may join the exclusion list."""
    v3_profile = {
        "voice": "v3_voice",
        "model_id": "eleven_v3",
        "stability": 0.5,
        "similarity_boost": 0.75,
        "style": 0.0,
        "speed": 1.0,
        "use_speaker_boost": True,
        "apply_text_normalization": "auto",
        "language": "",
    }
    result = resolver.resolve(
        options={"voice_profile": "V3"},
        voice_profiles={"V3": v3_profile},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.use_request_ids is False


def test_unknown_voice_profile_logs_warning_and_falls_back_to_defaults(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("WARNING", logger="resolver"):
        result = resolver.resolve(
            options={"voice_profile": "DoesNotExist"},
            voice_profiles={"NarratorSv": NARRATOR_SV},
            default_options=DEFAULTS,
            pipeline_language="en",
        )
    # Falls back to DEFAULTS — the voice_profile named DoesNotExist is
    # not in voice_profiles, so we treat it like "no profile".
    assert result.voice_id == "default_voice_id"
    assert result.profile_name is None
    # A warning was logged mentioning the missing profile name.
    # Use rec.getMessage() rather than rec.message — the latter is only
    # populated as a side effect of format() and isn't part of LogRecord's
    # stable public API.
    assert any("DoesNotExist" in rec.getMessage() for rec in caplog.records), (
        f"expected a warning mentioning 'DoesNotExist', got: {caplog.records}"
    )
