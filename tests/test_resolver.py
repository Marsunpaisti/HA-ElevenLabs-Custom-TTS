"""Unit tests for resolver.resolve() — pure function, no HA imports."""

from __future__ import annotations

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
