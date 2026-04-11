"""Profile / options / language resolution for the ElevenLabs TTS entity.

Pure helper module with no ``homeassistant.*`` imports. Both
``async_get_tts_audio`` and ``async_stream_tts_audio`` call
:func:`resolve` to produce a :class:`ResolvedTTSConfig` that bundles
every decision needed to call the ElevenLabs API — voice, model,
voice settings, language code, and request-id capability.

Keeping this out of ``tts.py`` means pytest can exercise it via the
existing ``pythonpath = ["custom_components/elevenlabs_custom_tts"]``
trick without loading ``__init__.py`` (which imports from
``homeassistant.*`` and therefore cannot run without HA core).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from elevenlabs import VoiceSettings

try:
    # Package-relative import — used when Home Assistant loads the
    # integration via ``custom_components.elevenlabs_custom_tts``.
    from .const import (
        ATTR_LANGUAGE,
        LANGUAGE_AUTO,
        MODELS_PREVIOUS_INFO_NOT_SUPPORTED,
    )
except ImportError:
    # Top-level import — used by pytest, which adds
    # ``custom_components/elevenlabs_custom_tts`` to ``sys.path`` via
    # ``pythonpath`` in pyproject.toml and imports this module as
    # ``resolver`` rather than as a package member. mypy only analyses
    # the relative-import branch above, so we silence its
    # import-not-found complaint here — the import is real at runtime
    # under pytest and pyflakes verifies the symbols exist.
    from const import (  # type: ignore[import-not-found, no-redef]
        ATTR_LANGUAGE,
        LANGUAGE_AUTO,
        MODELS_PREVIOUS_INFO_NOT_SUPPORTED,
    )

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResolvedTTSConfig:
    """Everything the TTS paths need after profile/options resolution.

    :attr voice_id: ElevenLabs voice ID to synthesize with.
    :attr model_id: ElevenLabs model ID.
    :attr voice_settings: Fully-constructed ``VoiceSettings`` for the API.
    :attr apply_text_normalization: ``"on"`` / ``"off"`` / ``"auto"``.
    :attr language_code: ISO code to pass as ``language_code``, or
        ``None`` if the caller should OMIT the parameter entirely (the
        "let ElevenLabs auto-detect" signal).
    :attr use_request_ids: ``True`` if the resolved model supports the
        ``previous_request_ids`` streaming parameter. Streaming path
        skips request-id capture/replay when this is ``False``.
    :attr profile_name: Name of the resolved voice profile, if any, for
        log messages. ``None`` when no profile was matched.
    """

    voice_id: str
    model_id: str
    voice_settings: VoiceSettings
    apply_text_normalization: str
    language_code: str | None
    use_request_ids: bool
    profile_name: str | None


def resolve(
    options: Mapping[str, Any],
    voice_profiles: Mapping[str, Mapping[str, Any]],
    default_options: Mapping[str, Any],
    pipeline_language: str,
) -> ResolvedTTSConfig:
    """Collapse per-call options, profile data, and the pipeline
    language into a single ``ResolvedTTSConfig``.

    This function is deliberately total: unknown profile names log a
    warning and fall through to the default-options branch rather than
    raising, mirroring the current behaviour of ``async_get_tts_audio``.
    """
    # Profile lookup:
    #   (a) explicit options["voice_profile"] takes priority
    #   (b) otherwise, options["voice"] may match a profile name (Assist
    #       pipeline passes the selected profile through as "voice")
    profile_name: str | None = options.get("voice_profile")
    if not profile_name and "voice" in options:
        potential = options["voice"]
        if potential in voice_profiles:
            profile_name = potential
            _LOGGER.debug(
                "Voice '%s' matches a voice profile, using profile settings",
                potential,
            )

    # Two-pass lookup: the first pass above sets profile_name from
    # either options["voice_profile"] (explicit) OR options["voice"]
    # (Assist pipeline path). This second pass resolves profile_name to
    # profile_data AND handles the "profile_name set but not found"
    # edge case with a warning + fall-through to defaults. Keep the two
    # passes separate — collapsing them would lose the warning path for
    # an explicit voice_profile that no longer exists in the config.
    profile_data: Mapping[str, Any] | None = None
    if profile_name:
        if profile_name in voice_profiles:
            profile_data = voice_profiles[profile_name]
        else:
            _LOGGER.warning(
                "Voice profile '%s' not found in profiles %s, using default options",
                profile_name,
                list(voice_profiles.keys()),
            )

    if profile_data is not None:
        # Profile branch: profile values are authoritative, per-call
        # options (except language) are intentionally NOT merged in here.
        merged: dict[str, Any] = {**default_options, **profile_data}
    else:
        # No profile branch: per-call options merge over defaults.
        merged = {**default_options, **options}
        # Clear profile_name so we don't claim to have resolved one below.
        profile_name = None

    voice_settings = VoiceSettings(
        stability=merged["stability"],
        similarity_boost=merged["similarity_boost"],
        style=merged["style"],
        use_speaker_boost=merged["use_speaker_boost"],
        speed=merged["speed"],
    )

    # Three-tier language resolution (highest wins):
    #   1. per-call options["language"]
    #   2. profile["language"] — read DIRECTLY from the profile dict,
    #      NOT from merged, so per-call overrides still work when a
    #      profile is active
    #   3. pipeline_language
    # LANGUAGE_AUTO at any level collapses to None (caller omits
    # language_code to let ElevenLabs auto-detect from the text).
    per_call_lang = options.get(ATTR_LANGUAGE)
    profile_lang = profile_data.get(ATTR_LANGUAGE) if profile_data else None

    if per_call_lang:
        resolved_lang = per_call_lang
    elif profile_lang:
        resolved_lang = profile_lang
    else:
        resolved_lang = pipeline_language

    # Log the tier breakdown so field troubleshooting of language-routing
    # bugs can see which of (per-call, profile, pipeline) won and what
    # the other two tiers held. Matches the pre-refactor debug line in
    # tts.py that Batch C removed when the resolution moved here.
    _LOGGER.debug(
        "Language resolution: per_call=%s profile=%s pipeline=%s -> resolved=%s",
        per_call_lang,
        profile_lang,
        pipeline_language,
        resolved_lang,
    )

    language_code: str | None = resolved_lang
    if language_code == LANGUAGE_AUTO:
        language_code = None

    model_id: str = merged["model_id"]

    return ResolvedTTSConfig(
        voice_id=merged["voice"],
        model_id=model_id,
        voice_settings=voice_settings,
        apply_text_normalization=merged["apply_text_normalization"],
        language_code=language_code,
        use_request_ids=model_id not in MODELS_PREVIOUS_INFO_NOT_SUPPORTED,
        profile_name=profile_name,
    )
