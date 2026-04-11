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
    raise NotImplementedError
