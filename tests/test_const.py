"""Data-invariant tests for const.py.

const.py is the only module in the integration that has no Home Assistant
imports, so it can be tested directly without pulling in HA core. These
tests validate internal consistency between the language and model dicts
— the kind of drift that caused real bugs on the multi-language branch
(e.g. the flash models were listed in MODEL_LANGUAGES but missing from
the config flow's model dropdown).
"""

from __future__ import annotations

import const


def test_supported_languages_non_empty() -> None:
    """SUPPORTED_LANGUAGES must cover at least the baseline ElevenLabs set."""
    assert len(const.SUPPORTED_LANGUAGES) >= 30
    # English is the default — if this ever drops out, something is very wrong.
    assert "en" in const.SUPPORTED_LANGUAGES


def test_supported_language_codes_look_valid() -> None:
    """Codes should be short ISO-style identifiers; names should be non-empty."""
    for code, name in const.SUPPORTED_LANGUAGES.items():
        assert isinstance(code, str)
        assert isinstance(name, str)
        assert 2 <= len(code) <= 3, f"language code {code!r} has unexpected length"
        assert code == code.lower(), f"language code {code!r} is not lowercase"
        assert name.strip(), f"language {code!r} has an empty display name"


def test_model_language_codes_are_subset_of_supported() -> None:
    """Every code used in MODEL_LANGUAGES must have a human-readable name.

    This is the main drift-guard. If someone adds a language to a model's
    capability list but forgets to add it to SUPPORTED_LANGUAGES, the UI
    dropdown would render a raw code with no label — this test catches
    that before it ships.
    """
    supported = set(const.SUPPORTED_LANGUAGES.keys())
    for model, langs in const.MODEL_LANGUAGES.items():
        missing = set(langs) - supported
        assert not missing, (
            f"model {model!r} lists language(s) {sorted(missing)} "
            f"that are not in SUPPORTED_LANGUAGES"
        )


def test_default_model_has_language_entry() -> None:
    """DEFAULT_MODEL must appear in MODEL_LANGUAGES so the filter logic works."""
    assert const.DEFAULT_MODEL in const.MODEL_LANGUAGES


def test_multilingual_models_include_english() -> None:
    """Sanity check: every model should at least support English."""
    for model, langs in const.MODEL_LANGUAGES.items():
        assert "en" in langs, f"model {model!r} does not list English support"


def test_language_auto_sentinel_distinct_from_none() -> None:
    """LANGUAGE_AUTO ('auto') must not collide with the empty-string 'no override' sentinel.

    The config flow and TTS resolution logic treat empty string as "fall
    through to the pipeline language" and "auto" as "omit the language_code
    parameter so ElevenLabs auto-detects". Conflating them would break
    multi-language behavior.
    """
    assert const.LANGUAGE_AUTO == "auto"
    assert const.LANGUAGE_AUTO != ""
    # And auto must not accidentally be in SUPPORTED_LANGUAGES either,
    # or it would show up twice in the dropdown.
    assert const.LANGUAGE_AUTO not in const.SUPPORTED_LANGUAGES


def test_attr_language_key_is_stable() -> None:
    """ATTR_LANGUAGE is the single source of truth for the profile language key.

    tts.py and config_flow.py both import this constant — if it changes,
    stored profiles become unreadable. Nail it down.
    """
    assert const.ATTR_LANGUAGE == "language"


def test_max_request_ids_is_three() -> None:
    """Matches HA core's ElevenLabs integration for previous_request_ids."""
    assert const.MAX_REQUEST_IDS == 3


def test_models_previous_info_not_supported_is_tuple() -> None:
    """Models that don't accept previous_request_ids on streaming endpoint.

    Currently only eleven_v3 per HA core's list; mirror it so graceful
    degradation stays in lockstep with upstream.
    """
    excluded = const.MODELS_PREVIOUS_INFO_NOT_SUPPORTED
    assert isinstance(excluded, tuple)
    assert "eleven_v3" in excluded
    # All our profile-selectable models MUST support previous_request_ids
    our_models = set(const.MODEL_LANGUAGES.keys())
    assert not (our_models & set(excluded)), (
        f"Profile models {our_models & set(excluded)} are on the "
        "exclusion list — streaming continuity will silently degrade"
    )
