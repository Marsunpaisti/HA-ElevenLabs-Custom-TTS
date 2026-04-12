"""ElevenLabs TTS platform."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections import deque
from collections.abc import AsyncGenerator
from typing import Any

import async_timeout
from elevenlabs.core import ApiError
from homeassistant.components.tts import (
    TextToSpeechEntity,
    TTSAudioRequest,
    TTSAudioResponse,
    TtsAudioType,
    Voice,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from sentence_stream import SentenceBoundaryDetector

from . import resolver
from .const import (
    ATTR_LANGUAGE,  # still used by async_get_supported_voices for profile filtering
    DEFAULT_APPLY_TEXT_NORMALIZATION,
    DEFAULT_MODEL,
    DEFAULT_SIMILARITY_BOOST,
    DEFAULT_SPEED,
    DEFAULT_STABILITY,
    DEFAULT_STYLE,
    DEFAULT_USE_SPEAKER_BOOST,
    DOMAIN,
    MAX_REQUEST_IDS,
    MODEL_LANGUAGES,
    SUPPORTED_LANGUAGES,
)
from .resolver import ResolvedTTSConfig

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up ElevenLabs TTS platform via config entry."""
    # Get the client from the integration data
    if DOMAIN not in hass.data or config_entry.entry_id not in hass.data[DOMAIN]:
        _LOGGER.error("ElevenLabs integration not loaded")
        return

    client = hass.data[DOMAIN][config_entry.entry_id]
    async_add_entities([ElevenLabsTTSProvider(hass, client, config_entry)])


class ElevenLabsTTSProvider(TextToSpeechEntity):
    """ElevenLabs TTS provider."""

    def __init__(self, hass: HomeAssistant, client, config_entry: ConfigEntry) -> None:
        """Initialize ElevenLabs TTS provider."""
        self.hass = hass
        self._client = client
        self._config_entry = config_entry
        # Set the entity name for entity ID generation
        self._name = "elevenlabs_custom_tts"
        # Set the friendly name that should appear in UI and registry
        self._attr_name = "ElevenLabs Custom TTS"
        self._friendly_name = "ElevenLabs Custom TTS"

    @property
    def name(self) -> str:
        """Return the name of the entity (for entity ID)."""
        return self._name

    @property
    def unique_id(self) -> str:
        """Return a unique ID for this TTS entity."""
        return f"{DOMAIN}_tts"

    @property
    def default_language(self) -> str:
        """Return the default language."""
        return "en"

    @property
    def supported_languages(self) -> list[str]:
        """Return list of supported languages.

        This deliberately reports every language ElevenLabs supports across
        any of its models. The goal is to keep the integration selectable
        in Home Assistant's Assist pipeline regardless of the pipeline's
        configured language — HA greys out TTS providers whose
        supported_languages list does not contain the pipeline language.
        """
        return list(SUPPORTED_LANGUAGES.keys())

    @property
    def supported_options(self) -> list[str]:
        """Return list of supported options."""
        return [
            "voice_profile",
            "voice",
            "model_id",
            "stability",
            "similarity_boost",
            "style",
            "speed",
            "use_speaker_boost",
            "apply_text_normalization",
            "language",
        ]

    @property
    def default_options(self) -> dict[str, Any]:
        """Return dict of default options."""
        # _profile_config_hash is a digest of every voice-profile setting.
        # HA's TTS manager merges default_options into the options dict
        # *before* generating the cache key, so when a profile is edited
        # (and the integration reloads) this hash changes, the cache key
        # changes, and stale cached audio is bypassed automatically.
        profiles = self._config_entry.options.get("voice_profiles", {})
        profiles_hash = hashlib.sha1(
            json.dumps(profiles, sort_keys=True).encode()
        ).hexdigest()[:8]
        return {
            "voice": "21m00Tcm4TlvDq8ikWAM",  # Default Rachel voice
            "model_id": DEFAULT_MODEL,
            "stability": DEFAULT_STABILITY,
            "similarity_boost": DEFAULT_SIMILARITY_BOOST,
            "style": DEFAULT_STYLE,
            "speed": DEFAULT_SPEED,
            "use_speaker_boost": DEFAULT_USE_SPEAKER_BOOST,
            "apply_text_normalization": DEFAULT_APPLY_TEXT_NORMALIZATION,
            "_profile_config_hash": profiles_hash,
        }

    @callback
    def async_get_supported_voices(self, language: str) -> list[Voice]:
        """Return voice profiles that are valid for the given language.

        Filtering rules:
          * Profiles with ANY language override (specific code or "auto")
            are always shown. The override is the user's explicit way of
            decoupling the profile from the pipeline language, so it must
            never be hidden by this filter.
          * Profiles without a language override are shown only when the
            profile's selected model supports the requested language
            (looked up in MODEL_LANGUAGES). This prevents, e.g., a
            monolingual English profile from appearing in a French pipeline.
        """
        voices: list[Voice] = []
        voice_profiles = self._config_entry.options.get("voice_profiles", {})

        _LOGGER.debug(
            "Getting supported voices for language '%s', found %d voice profiles",
            language,
            len(voice_profiles),
        )

        if not voice_profiles:
            _LOGGER.debug("No voice profiles configured, Assist will use default voice")
            return voices

        for profile_name, profile_data in voice_profiles.items():
            profile_lang = profile_data.get(ATTR_LANGUAGE)
            model_id = profile_data.get("model_id", DEFAULT_MODEL)

            if profile_lang:
                # Override set — always show (works around HA's UI gating
                # so a "Swedish Narrator" profile with language="sv" shows
                # up in every pipeline regardless of pipeline language).
                include = True
                reason = f"override={profile_lang}"
            else:
                # No override — gate on the profile's model capabilities.
                model_langs = MODEL_LANGUAGES.get(model_id, [])
                include = language in model_langs
                reason = (
                    f"model {model_id} {'supports' if include else 'does not support'} "
                    f"{language}"
                )

            if include:
                voices.append(Voice(voice_id=profile_name, name=profile_name))
                _LOGGER.debug(
                    "Included voice profile '%s' (%s)",
                    profile_name,
                    reason,
                )
            else:
                _LOGGER.debug(
                    "Excluded voice profile '%s' (%s)",
                    profile_name,
                    reason,
                )

        if not voices:
            _LOGGER.debug(
                "No voice profiles matched language '%s', Assist will use default voice",
                language,
            )

        return voices

    async def async_get_tts_audio(
        self, message: str, language: str, options: dict[str, Any] | None = None
    ) -> TtsAudioType:
        """Load TTS audio file from ElevenLabs."""
        _LOGGER.debug("TTS request received for message length: %d", len(message))
        _LOGGER.debug("Language: %s", language)
        _LOGGER.debug("Options: %s", options)

        if options is None:
            options = {}

        voice_profiles = self._config_entry.options.get("voice_profiles", {})
        resolved = resolver.resolve(
            options=options,
            voice_profiles=voice_profiles,
            default_options=self.default_options,
            pipeline_language=language,
        )

        _LOGGER.debug(
            "Resolved TTS config: voice=%s model=%s language_code=%s profile=%s",
            resolved.voice_id,
            resolved.model_id,
            resolved.language_code,
            resolved.profile_name,
        )

        try:
            with async_timeout.timeout(30):
                convert_params: dict[str, Any] = {
                    "text": message,
                    "voice_id": resolved.voice_id,
                    "model_id": resolved.model_id,
                    "voice_settings": resolved.voice_settings,
                    "apply_text_normalization": resolved.apply_text_normalization,
                    # Pin explicitly so a future SDK default change can't
                    # silently alter the returned format. Matches the
                    # streaming path and the ("mp3", bytes) return contract.
                    "output_format": "mp3_44100_128",
                }
                # Only include language_code when the resolver produced
                # an actual language; None means "omit the parameter so
                # ElevenLabs auto-detects from the text."
                if resolved.language_code is not None:
                    convert_params["language_code"] = resolved.language_code

                # Generate audio with ElevenLabs (async generator)
                audio_generator = self._client.text_to_speech.convert(**convert_params)

                # Collect all audio bytes from async generator
                audio_bytes = b""
                async for chunk in audio_generator:
                    audio_bytes += chunk

                if not audio_bytes:
                    _LOGGER.error("No audio data received from ElevenLabs")
                    return None

                _LOGGER.info(
                    "Successfully generated %d bytes of audio for voice %s%s",
                    len(audio_bytes),
                    resolved.voice_id,
                    f" using profile '{resolved.profile_name}'"
                    if resolved.profile_name
                    else "",
                )

                return ("mp3", audio_bytes)

        except TimeoutError:
            _LOGGER.error("Timeout generating TTS audio")
            return None
        except ApiError as err:
            _LOGGER.error("ElevenLabs API error: %s", err)
            return None
        except Exception as err:
            _LOGGER.error("Error generating TTS audio: %s", err)
            return None

    async def async_stream_tts_audio(
        self, request: TTSAudioRequest
    ) -> TTSAudioResponse:
        """Generate streamed speech from an incoming text generator.

        Consumes ``request.message_gen`` (an async generator of text
        chunks from HA's conversation layer — typically an LLM token
        stream) and returns a ``TTSAudioResponse`` whose ``data_gen``
        yields MP3 bytes as soon as each sentence is synthesized.

        The work runs inside ``_process_tts_stream`` — a lazy async
        generator that is not driven until HA's data_gen consumer
        starts iterating.
        """
        _LOGGER.debug(
            "Streaming TTS request received for language %s, options: %s",
            request.language,
            request.options,
        )
        voice_profiles = self._config_entry.options.get("voice_profiles", {})
        resolved = resolver.resolve(
            options=request.options,
            voice_profiles=voice_profiles,
            default_options=self.default_options,
            pipeline_language=request.language,
        )
        _LOGGER.debug(
            "Resolved streaming TTS config: voice=%s model=%s language_code=%s "
            "profile=%s use_request_ids=%s",
            resolved.voice_id,
            resolved.model_id,
            resolved.language_code,
            resolved.profile_name,
            resolved.use_request_ids,
        )
        return TTSAudioResponse("mp3", self._process_tts_stream(request, resolved))

    async def _process_tts_stream(
        self, request: TTSAudioRequest, resolved: ResolvedTTSConfig
    ) -> AsyncGenerator[bytes]:
        """Run the sentence-pipelined streaming synthesis loop.

        Ported from Home Assistant core's
        homeassistant/components/elevenlabs/tts.py::_process_tts_stream
        (introduced in core PR #154663, October 2025) and adapted to
        consume the resolver's ResolvedTTSConfig. See
        docs/superpowers/specs/2026-04-11-streaming-tts-design.md for
        the design rationale.
        """
        boundary_detector = SentenceBoundaryDetector()
        sentences: list[str] = []
        sentences_ready = asyncio.Event()
        sentences_complete = False
        previous_request_ids: deque[str] = deque(maxlen=MAX_REQUEST_IDS)

        base_stream_params: dict[str, Any] = {
            "voice_id": resolved.voice_id,
            "model_id": resolved.model_id,
            "voice_settings": resolved.voice_settings,
            "output_format": "mp3_44100_128",
            "apply_text_normalization": resolved.apply_text_normalization,
        }
        if resolved.language_code is not None:
            base_stream_params["language_code"] = resolved.language_code

        _LOGGER.debug("Starting streaming TTS with base params: %s", base_stream_params)

        async def _add_sentences() -> None:
            nonlocal sentences_complete
            try:
                async for text_chunk in request.message_gen:
                    for sentence in boundary_detector.add_chunk(text_chunk):
                        if sentence.strip():
                            sentences.append(sentence)
                    if sentences:
                        sentences_ready.set()
                if trailing := boundary_detector.finish():
                    sentences.append(trailing)
            finally:
                sentences_complete = True
                sentences_ready.set()

        accumulator_task = self.hass.async_create_background_task(
            _add_sentences(), name="elevenlabs_custom_tts_add_sentences"
        )

        try:
            # Schedule: synthesize the first sentence immediately for
            # lowest time-to-first-audio, the next three while the first
            # plays, then all remaining together.
            sentence_schedule: list[int] = [1, 3]
            while True:
                await sentences_ready.wait()
                if not sentences_complete:
                    sentences_ready.clear()

                if not sentences:
                    if sentences_complete:
                        break
                    continue

                # Snapshot-then-clear is atomic because asyncio's
                # cooperative scheduling guarantees no interleaving
                # between these two lines (no `await` between them).
                # Do NOT introduce an await here — a future reader
                # might be tempted by e.g. logging, and doing so would
                # silently allow the accumulator to append after the
                # snapshot but before the clear, losing those sentences.
                new_sentences = sentences[:]
                sentences.clear()

                while new_sentences:
                    if sentence_schedule:
                        take = sentence_schedule.pop(0)
                    else:
                        take = len(new_sentences)
                    batch = new_sentences[:take]
                    new_sentences = new_sentences[take:]
                    text = " ".join(batch).strip()
                    if not text:
                        continue

                    kwargs: dict[str, Any] = base_stream_params | {"text": text}
                    if previous_request_ids:
                        kwargs["previous_request_ids"] = list(previous_request_ids)

                    _LOGGER.debug(
                        "Synthesizing streaming TTS batch of %d sentence(s): %r",
                        len(batch),
                        text,
                    )

                    try:
                        async with self._client.text_to_speech.with_raw_response.stream(
                            **kwargs
                        ) as stream:
                            async for chunk_bytes in stream.data:
                                yield chunk_bytes
                            if resolved.use_request_ids:
                                if rid := stream.headers.get("request-id"):
                                    previous_request_ids.append(rid)
                                    _LOGGER.debug(
                                        "Captured request-id %s for next batch",
                                        rid,
                                    )
                                else:
                                    _LOGGER.debug(
                                        "No request-id header returned; clearing "
                                        "previous_request_ids"
                                    )
                                    previous_request_ids.clear()
                    except ApiError as exc:
                        _LOGGER.warning(
                            "ElevenLabs streaming TTS failed: %s",
                            exc,
                            exc_info=True,
                        )
                        raise HomeAssistantError(
                            f"ElevenLabs streaming TTS failed: {exc}"
                        ) from exc
        finally:
            # Guarantee the accumulator task is cancelled on any exit
            # path — normal completion, ApiError, GeneratorExit from an
            # HA consumer stopping early, or anything else. Improvement
            # over HA core which only cancels inside the ApiError branch.
            if not accumulator_task.done():
                accumulator_task.cancel()
            try:
                await accumulator_task
            except asyncio.CancelledError:
                # Expected when we called cancel() above.
                pass
            except Exception:
                # request.message_gen raised (LLM error, cancellation, etc.)
                # Do NOT re-raise — the exception happened in a sibling
                # background task, so propagating it through the generator
                # would be misleading to HA's data_gen consumer, which has
                # already been handed whatever audio the synth loop managed
                # to produce before sentences_complete was set. Log it as a
                # warning so it's visible but terminate the stream cleanly.
                # This matches the spec's error-handling mode 5 promise
                # (user hears the partial message) and improves on HA
                # core's behaviour, which lets the task exception become
                # an asyncio "Task exception was never retrieved" warning.
                _LOGGER.warning(
                    "Sentence accumulator raised while streaming TTS",
                    exc_info=True,
                )
