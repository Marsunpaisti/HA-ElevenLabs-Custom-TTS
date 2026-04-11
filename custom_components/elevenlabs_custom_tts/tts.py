"""ElevenLabs TTS platform."""

from __future__ import annotations

import logging
from typing import Any

import async_timeout
from elevenlabs.core import ApiError
from homeassistant.components.tts import TextToSpeechEntity, TtsAudioType, Voice
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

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
    MODEL_LANGUAGES,
    SUPPORTED_LANGUAGES,
)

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
        return {
            "voice": "21m00Tcm4TlvDq8ikWAM",  # Default Rachel voice
            "model_id": DEFAULT_MODEL,
            "stability": DEFAULT_STABILITY,
            "similarity_boost": DEFAULT_SIMILARITY_BOOST,
            "style": DEFAULT_STYLE,
            "speed": DEFAULT_SPEED,
            "use_speaker_boost": DEFAULT_USE_SPEAKER_BOOST,
            "apply_text_normalization": DEFAULT_APPLY_TEXT_NORMALIZATION,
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
