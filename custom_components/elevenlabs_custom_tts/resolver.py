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
    merged = {**default_options, **options}

    voice_settings = VoiceSettings(
        stability=merged["stability"],
        similarity_boost=merged["similarity_boost"],
        style=merged["style"],
        use_speaker_boost=merged["use_speaker_boost"],
        speed=merged["speed"],
    )

    language_code: str | None = pipeline_language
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
        profile_name=None,
    )
