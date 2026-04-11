"""Constants for the ElevenLabs Custom TTS integration."""

DOMAIN = "elevenlabs_custom_tts"

# Configuration constants
CONF_API_KEY = "api_key"

# Service names
SERVICE_GET_VOICES = "get_voices"
SERVICE_GENERATE_VOICE = "generate_voice"

# Service parameters
ATTR_TEXT = "text"
ATTR_MODEL_ID = "model_id"
ATTR_VOICE_ID = "voice_id"
ATTR_VOICE = "voice"
ATTR_PROFILE_NAME = "profile_name"
ATTR_STABILITY = "stability"
ATTR_USE_SPEAKER_BOOST = "use_speaker_boost"
ATTR_SIMILARITY_BOOST = "similarity_boost"
ATTR_STYLE = "style"
ATTR_SPEED = "speed"
ATTR_OUTPUT_PATH = "output_path"
ATTR_APPLY_TEXT_NORMALIZATION = "apply_text_normalization"

# Voice filtering parameters
ATTR_VOICE_TYPE = "voice_type"
ATTR_SEARCH_TEXT = "search_text"

# Media player parameters
ATTR_MEDIA_PLAYER_ENTITY = "media_player_entity"

# Defaults
DEFAULT_MODEL = "eleven_multilingual_v2"
DEFAULT_STABILITY = 0.5
DEFAULT_SIMILARITY_BOOST = 0.75
DEFAULT_STYLE = 0.0
DEFAULT_SPEED = 1.0
DEFAULT_USE_SPEAKER_BOOST = True
DEFAULT_APPLY_TEXT_NORMALIZATION = "auto"

# Language override sentinel — when a profile or per-call option is set to
# this value, the integration omits the language_code parameter from the
# ElevenLabs API call so ElevenLabs auto-detects the language from the text.
LANGUAGE_AUTO = "auto"

# Profile key for the language override field.
ATTR_LANGUAGE = "language"

# All languages ElevenLabs supports across any of their models.
# Key: ISO 639-1 code (or ElevenLabs' own code, e.g. "fil" for Filipino).
# Value: human-readable name shown in the HA UI language dropdown.
# Source: https://elevenlabs.io/docs/overview/models (verified 2026-04-09)
SUPPORTED_LANGUAGES = {
    "en": "English",
    "ja": "Japanese",
    "zh": "Chinese",
    "de": "German",
    "hi": "Hindi",
    "fr": "French",
    "ko": "Korean",
    "pt": "Portuguese",
    "it": "Italian",
    "es": "Spanish",
    "id": "Indonesian",
    "nl": "Dutch",
    "tr": "Turkish",
    "fil": "Filipino",
    "pl": "Polish",
    "sv": "Swedish",
    "bg": "Bulgarian",
    "ro": "Romanian",
    "ar": "Arabic",
    "cs": "Czech",
    "el": "Greek",
    "fi": "Finnish",
    "hr": "Croatian",
    "ms": "Malay",
    "sk": "Slovak",
    "da": "Danish",
    "ta": "Tamil",
    "uk": "Ukrainian",
    "ru": "Russian",
    "hu": "Hungarian",
    "no": "Norwegian",
    "vi": "Vietnamese",
}

# Which languages each model supports. Used by async_get_supported_voices
# to filter the voice list presented to Assist pipelines so that a
# monolingual profile doesn't appear in a non-English pipeline's dropdown.
_MULTILINGUAL_V2_LANGS = (
    "en",
    "ja",
    "zh",
    "de",
    "hi",
    "fr",
    "ko",
    "pt",
    "it",
    "es",
    "id",
    "nl",
    "tr",
    "fil",
    "pl",
    "sv",
    "bg",
    "ro",
    "ar",
    "cs",
    "el",
    "fi",
    "hr",
    "ms",
    "sk",
    "da",
    "ta",
    "uk",
    "ru",
)

MODEL_LANGUAGES = {
    "eleven_multilingual_v2": list(_MULTILINGUAL_V2_LANGS),
    "eleven_turbo_v2_5": list(_MULTILINGUAL_V2_LANGS) + ["hu", "no", "vi"],
    "eleven_flash_v2_5": list(_MULTILINGUAL_V2_LANGS) + ["hu", "no", "vi"],
    "eleven_flash_v2": ["en"],
    "eleven_turbo_v2": ["en"],
    "eleven_monolingual_v1": ["en"],
}

# Streaming TTS constants — mirrored from Home Assistant core's built-in
# elevenlabs integration (homeassistant/components/elevenlabs/const.py) so
# our streaming path stays in lockstep with upstream behaviour.
MAX_REQUEST_IDS = 3

# Models that do NOT accept `previous_request_ids` on the streaming
# endpoint. Used by the streaming TTS path to skip request-id
# capture/replay for these models — they still stream, just without
# prosody continuity across sentence batches. None of our profile-
# selectable models are currently on this list; it exists as forward
# compatibility for future ElevenLabs models.
MODELS_PREVIOUS_INFO_NOT_SUPPORTED: tuple[str, ...] = ("eleven_v3",)
