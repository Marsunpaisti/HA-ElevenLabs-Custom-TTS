# Multi-Language Support Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add optional per-profile language override with auto-detect support, and expose all ElevenLabs-supported languages to Home Assistant so the TTS provider is never greyed out in non-English Assist pipelines.

**Architecture:** Hardcoded language lists in `const.py` (`SUPPORTED_LANGUAGES` for all languages, `MODEL_LANGUAGES` for per-model capabilities). TTS entity reports all supported languages. Voice profiles gain an optional `language` field stored in config entry options. Language resolution at TTS time follows a three-tier priority: per-call option → profile override → HA pipeline language, with `"auto"` meaning "omit `language_code` so ElevenLabs auto-detects."

**Tech Stack:** Home Assistant custom integration, Python 3, voluptuous schemas, elevenlabs SDK 2.3.0.

**Spec reference:** `docs/superpowers/specs/2026-04-09-multi-language-support-design.md`

**Note on testing:** This integration has no automated test suite. All verification steps are either file inspection or manual testing in a Home Assistant dev instance. Follow the manual test procedure in Task 10 to validate the feature end-to-end.

---

## Task 1: Add language constants to `const.py`

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/const.py`

- [ ] **Step 1: Read the current `const.py` to confirm its contents**

Run: `cat custom_components/elevenlabs_custom_tts/const.py`

Confirm it ends with `DEFAULT_APPLY_TEXT_NORMALIZATION = "auto"` and that no `SUPPORTED_LANGUAGES` or `MODEL_LANGUAGES` constants exist yet.

- [ ] **Step 2: Append the new constants**

Add the following block to the end of `custom_components/elevenlabs_custom_tts/const.py`:

```python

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
_MULTILINGUAL_V2_LANGS = [
    "en", "ja", "zh", "de", "hi", "fr", "ko", "pt", "it", "es",
    "id", "nl", "tr", "fil", "pl", "sv", "bg", "ro", "ar", "cs",
    "el", "fi", "hr", "ms", "sk", "da", "ta", "uk", "ru",
]

MODEL_LANGUAGES = {
    "eleven_multilingual_v2": _MULTILINGUAL_V2_LANGS,
    "eleven_turbo_v2_5": _MULTILINGUAL_V2_LANGS + ["hu", "no", "vi"],
    "eleven_flash_v2_5": _MULTILINGUAL_V2_LANGS + ["hu", "no", "vi"],
    "eleven_turbo_v2": ["en"],
    "eleven_monolingual_v1": ["en"],
}
```

- [ ] **Step 3: Verify the file contents**

Run: `cat custom_components/elevenlabs_custom_tts/const.py | tail -60`

Expected: The last ~60 lines show the new constants block exactly as above.

- [ ] **Step 4: Verify Python syntax**

Run: `python -c "import ast; ast.parse(open('custom_components/elevenlabs_custom_tts/const.py').read()); print('OK')"`

Expected: `OK`

- [ ] **Step 5: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/const.py
git commit -m "Add language constants for multi-language support

- LANGUAGE_AUTO sentinel for the auto-detect behavior
- ATTR_LANGUAGE key for the profile language field
- SUPPORTED_LANGUAGES dict with all 32 ElevenLabs languages
- MODEL_LANGUAGES dict mapping models to their supported languages"
```

---

## Task 2: Expand `supported_languages` and add `"language"` to `supported_options` in `tts.py`

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/tts.py`

- [ ] **Step 1: Update the imports block to pull in the new constants**

Replace the existing import block in `custom_components/elevenlabs_custom_tts/tts.py` (lines 18-27):

```python
from .const import (
    DOMAIN,
    DEFAULT_MODEL,
    DEFAULT_STABILITY,
    DEFAULT_SIMILARITY_BOOST,
    DEFAULT_STYLE,
    DEFAULT_SPEED,
    DEFAULT_USE_SPEAKER_BOOST,
    DEFAULT_APPLY_TEXT_NORMALIZATION,
)
```

With:

```python
from .const import (
    DOMAIN,
    DEFAULT_MODEL,
    DEFAULT_STABILITY,
    DEFAULT_SIMILARITY_BOOST,
    DEFAULT_STYLE,
    DEFAULT_SPEED,
    DEFAULT_USE_SPEAKER_BOOST,
    DEFAULT_APPLY_TEXT_NORMALIZATION,
    LANGUAGE_AUTO,
    SUPPORTED_LANGUAGES,
    MODEL_LANGUAGES,
)
```

- [ ] **Step 2: Replace the hardcoded `SUPPORT_LANGUAGES` list**

Find this line in `custom_components/elevenlabs_custom_tts/tts.py` (around line 31):

```python
SUPPORT_LANGUAGES = ["en", "es", "fr", "de", "it", "pt", "pl", "tr", "ru", "nl", "cs", "ar", "zh", "ja", "hu", "ko"]
```

Delete it entirely. The `supported_languages` property will reference `SUPPORTED_LANGUAGES` from const.py instead.

- [ ] **Step 3: Update the `supported_languages` property**

Find the property (around lines 77-80):

```python
    @property
    def supported_languages(self) -> list[str]:
        """Return list of supported languages."""
        return SUPPORT_LANGUAGES
```

Replace with:

```python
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
```

- [ ] **Step 4: Add `"language"` to `supported_options`**

Find the property (around lines 82-95):

```python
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
            "apply_text_normalization"
        ]
```

Replace with:

```python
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
```

- [ ] **Step 5: Verify Python syntax**

Run: `python -c "import ast; ast.parse(open('custom_components/elevenlabs_custom_tts/tts.py').read()); print('OK')"`

Expected: `OK`

- [ ] **Step 6: Verify there are no lingering references to `SUPPORT_LANGUAGES`**

Run: `grep -n "SUPPORT_LANGUAGES" custom_components/elevenlabs_custom_tts/tts.py`

Expected: no output (the old constant has been fully removed).

- [ ] **Step 7: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/tts.py
git commit -m "Expand TTS supported_languages and add language option

- Import SUPPORTED_LANGUAGES/MODEL_LANGUAGES/LANGUAGE_AUTO from const
- Report all 32 ElevenLabs languages so HA stops greying out the
  provider in non-English Assist pipelines
- Add 'language' to supported_options for per-call overrides"
```

---

## Task 3: Three-tier language resolution in `async_get_tts_audio`

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/tts.py` (the `async_get_tts_audio` method)

- [ ] **Step 1: Locate the existing convert_params block**

Run: `grep -n "convert_params" custom_components/elevenlabs_custom_tts/tts.py`

You should see the block around lines 207-214. Read lines 185-215 to confirm the surrounding context matches what the edit below expects.

- [ ] **Step 2: Add language resolution logic before the VoiceSettings construction**

Find this block in `async_get_tts_audio` (around lines 186-194):

```python
        voice_id = merged_options["voice"]
        model_id = merged_options["model_id"]
        stability = merged_options["stability"]
        similarity_boost = merged_options["similarity_boost"]
        style = merged_options["style"]
        speed = merged_options["speed"]
        use_speaker_boost = merged_options["use_speaker_boost"]
        apply_text_normalization = merged_options["apply_text_normalization"]
```

Replace with:

```python
        voice_id = merged_options["voice"]
        model_id = merged_options["model_id"]
        stability = merged_options["stability"]
        similarity_boost = merged_options["similarity_boost"]
        style = merged_options["style"]
        speed = merged_options["speed"]
        use_speaker_boost = merged_options["use_speaker_boost"]
        apply_text_normalization = merged_options["apply_text_normalization"]

        # Resolve which language the TTS call should use.
        # Priority (highest to lowest):
        #   1. per-call "language" option (from tts.speak options)
        #   2. voice profile's "language" field (if a profile is in use)
        #   3. HA pipeline language (the `language` arg to this method)
        # A value of LANGUAGE_AUTO ("auto") at any level means "omit the
        # language_code parameter so ElevenLabs auto-detects from text."
        per_call_lang = options.get("language")
        profile_lang = None
        if voice_profile_name and voice_profile_name in voice_profiles:
            profile_lang = voice_profiles[voice_profile_name].get("language")

        if per_call_lang:
            resolved_language = per_call_lang
        elif profile_lang:
            resolved_language = profile_lang
        else:
            resolved_language = language

        _LOGGER.debug(
            "Language resolution: per_call=%s profile=%s pipeline=%s -> resolved=%s",
            per_call_lang, profile_lang, language, resolved_language,
        )
```

- [ ] **Step 3: Rewrite the convert_params block to conditionally include `language_code`**

Find this block (around lines 207-214):

```python
                # Prepare conversion parameters
                convert_params = {
                    "text": message,
                    "voice_id": voice_id,
                    "model_id": model_id,
                    "voice_settings": voice_settings,
                    "language_code": language,
                    "apply_text_normalization": apply_text_normalization,
                }
```

Replace with:

```python
                # Prepare conversion parameters
                convert_params = {
                    "text": message,
                    "voice_id": voice_id,
                    "model_id": model_id,
                    "voice_settings": voice_settings,
                    "apply_text_normalization": apply_text_normalization,
                }

                # Only include language_code when the caller wants to
                # enforce a specific language. LANGUAGE_AUTO means "let
                # ElevenLabs auto-detect from the text," which we achieve
                # by omitting the parameter entirely.
                if resolved_language and resolved_language != LANGUAGE_AUTO:
                    convert_params["language_code"] = resolved_language
```

- [ ] **Step 4: Verify Python syntax**

Run: `python -c "import ast; ast.parse(open('custom_components/elevenlabs_custom_tts/tts.py').read()); print('OK')"`

Expected: `OK`

- [ ] **Step 5: Verify the edit by reading the updated method**

Run: `sed -n '180,235p' custom_components/elevenlabs_custom_tts/tts.py`

Expected: The output shows the new language resolution block immediately after `apply_text_normalization = ...`, and the `convert_params` block no longer has a hardcoded `"language_code": language` line — `language_code` is added conditionally below.

- [ ] **Step 6: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/tts.py
git commit -m "Implement three-tier language resolution in async_get_tts_audio

Priority: per-call option > profile language > HA pipeline language.
LANGUAGE_AUTO at any level omits language_code so ElevenLabs
auto-detects from text content."
```

---

## Task 4: Voice filtering in `async_get_supported_voices`

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/tts.py` (the `async_get_supported_voices` method)

- [ ] **Step 1: Read the current method to confirm context**

Run: `sed -n '111,145p' custom_components/elevenlabs_custom_tts/tts.py`

Confirm the method matches the structure in the description below before editing.

- [ ] **Step 2: Replace the method body with language-aware filtering**

Find the current method (around lines 111-142):

```python
    @callback
    def async_get_supported_voices(self, language: str) -> list[Voice]:
        """Return list of supported voices for Assist pipeline."""
        voices = []
        
        # Get voice profiles from config entry
        voice_profiles = self._config_entry.options.get("voice_profiles", {})
        
        _LOGGER.debug("Getting supported voices for language %s, found %d voice profiles", 
                     language, len(voice_profiles))
        
        # Add each configured voice profile as a selectable voice
        for profile_name, profile_data in voice_profiles.items():
            voice_id = profile_data.get("voice", "")
            
            # Create a Voice object for this profile
            # The voice_id in Voice() becomes the identifier used in the Assist pipeline
            # When selected, it will be passed as the "voice" option to async_get_tts_audio
            voices.append(
                Voice(
                    voice_id=profile_name,  # Use profile name as the voice identifier
                    name=profile_name,  # Display name in UI
                )
            )
            _LOGGER.debug("Added voice profile '%s' (ElevenLabs voice: %s) to supported voices", 
                         profile_name, voice_id)
        
        # If no profiles configured, return empty list to use default
        if not voices:
            _LOGGER.debug("No voice profiles configured, Assist will use default voice")
        
        return voices
```

Replace with:

```python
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
        voices = []
        voice_profiles = self._config_entry.options.get("voice_profiles", {})

        _LOGGER.debug(
            "Getting supported voices for language '%s', found %d voice profiles",
            language, len(voice_profiles),
        )

        for profile_name, profile_data in voice_profiles.items():
            profile_lang = profile_data.get("language")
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
                voices.append(
                    Voice(voice_id=profile_name, name=profile_name)
                )
                _LOGGER.debug(
                    "Included voice profile '%s' (%s)", profile_name, reason,
                )
            else:
                _LOGGER.debug(
                    "Excluded voice profile '%s' (%s)", profile_name, reason,
                )

        if not voices:
            _LOGGER.debug(
                "No voice profiles matched language '%s', Assist will use default voice",
                language,
            )

        return voices
```

- [ ] **Step 3: Verify Python syntax**

Run: `python -c "import ast; ast.parse(open('custom_components/elevenlabs_custom_tts/tts.py').read()); print('OK')"`

Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/tts.py
git commit -m "Filter voices in async_get_supported_voices by model capability

Profiles with a language override (specific code or 'auto') are
always shown — the override is the user's way of decoupling the
profile from the pipeline language. Profiles without an override
are shown only when the profile's model supports the requested
language via MODEL_LANGUAGES."
```

---

## Task 5: Add `Language Override` field to config flow forms

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/config_flow.py`

- [ ] **Step 1: Add the new imports**

Find the import block at the top of `custom_components/elevenlabs_custom_tts/config_flow.py` (around lines 17-26):

```python
from .const import (
    DOMAIN,
    DEFAULT_MODEL,
    DEFAULT_STABILITY,
    DEFAULT_SIMILARITY_BOOST,
    DEFAULT_STYLE,
    DEFAULT_SPEED,
    DEFAULT_USE_SPEAKER_BOOST,
    DEFAULT_APPLY_TEXT_NORMALIZATION,
)
```

Replace with:

```python
from .const import (
    DOMAIN,
    DEFAULT_MODEL,
    DEFAULT_STABILITY,
    DEFAULT_SIMILARITY_BOOST,
    DEFAULT_STYLE,
    DEFAULT_SPEED,
    DEFAULT_USE_SPEAKER_BOOST,
    DEFAULT_APPLY_TEXT_NORMALIZATION,
    LANGUAGE_AUTO,
    SUPPORTED_LANGUAGES,
)
```

- [ ] **Step 2: Add the friendly-label key constant and a helper to build the language choices**

Find the friendly-label constants block (around lines 29-37):

```python
# Schema field mappings for user-friendly labels
PROFILE_NAME_KEY = "Profile Name"
VOICE_ID_KEY = "Voice ID" 
MODEL_KEY = "Model"
STABILITY_KEY = "Voice Stability (0.0-1.0)"
SIMILARITY_KEY = "Similarity Boost (0.0-1.0)"
STYLE_KEY = "Style Exaggeration (0.0-1.0)"
SPEED_KEY = "Speech Speed (0.25-4.0)"
SPEAKER_BOOST_KEY = "Enable Speaker Boost"
APPLY_TEXT_NORMALIZATION_KEY = "Apply Text Normalization"
```

Replace with:

```python
# Schema field mappings for user-friendly labels
PROFILE_NAME_KEY = "Profile Name"
VOICE_ID_KEY = "Voice ID"
MODEL_KEY = "Model"
STABILITY_KEY = "Voice Stability (0.0-1.0)"
SIMILARITY_KEY = "Similarity Boost (0.0-1.0)"
STYLE_KEY = "Style Exaggeration (0.0-1.0)"
SPEED_KEY = "Speech Speed (0.25-4.0)"
SPEAKER_BOOST_KEY = "Enable Speaker Boost"
APPLY_TEXT_NORMALIZATION_KEY = "Apply Text Normalization"
LANGUAGE_KEY = "Language Override"

# Sentinel value used by the form to represent "no override". Stored in
# the profile as an empty string so the TTS resolution logic treats it
# as "fall through to the pipeline language."
LANGUAGE_NONE = ""

def _build_language_choices() -> dict[str, str]:
    """Build the Language Override dropdown choices.

    Returns an ordered dict whose keys are the values stored in the
    profile and whose values are the human-readable labels shown in the
    Home Assistant UI.
    """
    choices: dict[str, str] = {
        LANGUAGE_NONE: "Use pipeline language (default)",
        LANGUAGE_AUTO: "Auto-detect (ElevenLabs chooses from text)",
    }
    for code, name in SUPPORTED_LANGUAGES.items():
        choices[code] = f"{name} ({code})"
    return choices
```

- [ ] **Step 3: Update `_map_form_data_to_profile` to write the language field**

Find the function (around lines 39-50):

```python
def _map_form_data_to_profile(user_input: dict[str, Any]) -> dict[str, Any]:
    """Map form data with friendly keys back to profile data with standard keys."""
    return {
        "voice": user_input.get(VOICE_ID_KEY, ""),
        "model_id": user_input.get(MODEL_KEY, DEFAULT_MODEL),
        "stability": user_input.get(STABILITY_KEY, DEFAULT_STABILITY),
        "similarity_boost": user_input.get(SIMILARITY_KEY, DEFAULT_SIMILARITY_BOOST),
        "style": user_input.get(STYLE_KEY, DEFAULT_STYLE),
        "speed": user_input.get(SPEED_KEY, DEFAULT_SPEED),
        "use_speaker_boost": user_input.get(SPEAKER_BOOST_KEY, DEFAULT_USE_SPEAKER_BOOST),
        "apply_text_normalization": user_input.get(APPLY_TEXT_NORMALIZATION_KEY, DEFAULT_APPLY_TEXT_NORMALIZATION),
    }
```

Replace with:

```python
def _map_form_data_to_profile(user_input: dict[str, Any]) -> dict[str, Any]:
    """Map form data with friendly keys back to profile data with standard keys."""
    return {
        "voice": user_input.get(VOICE_ID_KEY, ""),
        "model_id": user_input.get(MODEL_KEY, DEFAULT_MODEL),
        "stability": user_input.get(STABILITY_KEY, DEFAULT_STABILITY),
        "similarity_boost": user_input.get(SIMILARITY_KEY, DEFAULT_SIMILARITY_BOOST),
        "style": user_input.get(STYLE_KEY, DEFAULT_STYLE),
        "speed": user_input.get(SPEED_KEY, DEFAULT_SPEED),
        "use_speaker_boost": user_input.get(SPEAKER_BOOST_KEY, DEFAULT_USE_SPEAKER_BOOST),
        "apply_text_normalization": user_input.get(APPLY_TEXT_NORMALIZATION_KEY, DEFAULT_APPLY_TEXT_NORMALIZATION),
        "language": user_input.get(LANGUAGE_KEY, LANGUAGE_NONE),
    }
```

- [ ] **Step 4: Update `_map_profile_to_form_data` to read the language field**

Find the function (around lines 52-64):

```python
def _map_profile_to_form_data(profile_name: str, profile_data: dict[str, Any]) -> dict[str, Any]:
    """Map profile data with standard keys to form data with friendly keys."""
    return {
        PROFILE_NAME_KEY: profile_name,
        VOICE_ID_KEY: profile_data.get("voice", ""),
        MODEL_KEY: profile_data.get("model_id", DEFAULT_MODEL),
        STABILITY_KEY: profile_data.get("stability", DEFAULT_STABILITY),
        SIMILARITY_KEY: profile_data.get("similarity_boost", DEFAULT_SIMILARITY_BOOST),
        STYLE_KEY: profile_data.get("style", DEFAULT_STYLE),
        SPEED_KEY: profile_data.get("speed", DEFAULT_SPEED),
        SPEAKER_BOOST_KEY: profile_data.get("use_speaker_boost", DEFAULT_USE_SPEAKER_BOOST),
        APPLY_TEXT_NORMALIZATION_KEY: profile_data.get("apply_text_normalization", DEFAULT_APPLY_TEXT_NORMALIZATION),
    }
```

Replace with:

```python
def _map_profile_to_form_data(profile_name: str, profile_data: dict[str, Any]) -> dict[str, Any]:
    """Map profile data with standard keys to form data with friendly keys."""
    return {
        PROFILE_NAME_KEY: profile_name,
        VOICE_ID_KEY: profile_data.get("voice", ""),
        MODEL_KEY: profile_data.get("model_id", DEFAULT_MODEL),
        STABILITY_KEY: profile_data.get("stability", DEFAULT_STABILITY),
        SIMILARITY_KEY: profile_data.get("similarity_boost", DEFAULT_SIMILARITY_BOOST),
        STYLE_KEY: profile_data.get("style", DEFAULT_STYLE),
        SPEED_KEY: profile_data.get("speed", DEFAULT_SPEED),
        SPEAKER_BOOST_KEY: profile_data.get("use_speaker_boost", DEFAULT_USE_SPEAKER_BOOST),
        APPLY_TEXT_NORMALIZATION_KEY: profile_data.get("apply_text_normalization", DEFAULT_APPLY_TEXT_NORMALIZATION),
        LANGUAGE_KEY: profile_data.get("language", LANGUAGE_NONE),
    }
```

- [ ] **Step 5: Add the Language Override field to the `add_profile` schema**

Find the `async_step_add_profile` return block (around lines 206-237), specifically the `vol.Schema({...})` passed to `self.async_show_form`. Find this closing entry:

```python
                vol.Optional(SPEAKER_BOOST_KEY, default=DEFAULT_USE_SPEAKER_BOOST): bool,
                vol.Optional(APPLY_TEXT_NORMALIZATION_KEY, default=DEFAULT_APPLY_TEXT_NORMALIZATION): vol.In([
                    "on",
                    "off",
                    "auto"
                ]),
            }),
            errors=errors,
        )
```

Replace with:

```python
                vol.Optional(SPEAKER_BOOST_KEY, default=DEFAULT_USE_SPEAKER_BOOST): bool,
                vol.Optional(APPLY_TEXT_NORMALIZATION_KEY, default=DEFAULT_APPLY_TEXT_NORMALIZATION): vol.In([
                    "on",
                    "off",
                    "auto"
                ]),
                vol.Optional(LANGUAGE_KEY, default=LANGUAGE_NONE): vol.In(_build_language_choices()),
            }),
            errors=errors,
        )
```

- [ ] **Step 6: Add the Language Override field to the `edit_profile` schema**

Find the schema in `async_step_modify_profile` where `edit_profile` form is shown (around lines 254-283). Find this closing entry:

```python
                        vol.Optional(SPEAKER_BOOST_KEY, default=form_data[SPEAKER_BOOST_KEY]): bool,
                        vol.Optional(APPLY_TEXT_NORMALIZATION_KEY, default=form_data[APPLY_TEXT_NORMALIZATION_KEY]): vol.In([
                            "on",
                            "off",
                            "auto"
                        ]),
                    })
                )
```

Replace with:

```python
                        vol.Optional(SPEAKER_BOOST_KEY, default=form_data[SPEAKER_BOOST_KEY]): bool,
                        vol.Optional(APPLY_TEXT_NORMALIZATION_KEY, default=form_data[APPLY_TEXT_NORMALIZATION_KEY]): vol.In([
                            "on",
                            "off",
                            "auto"
                        ]),
                        vol.Optional(LANGUAGE_KEY, default=form_data.get(LANGUAGE_KEY, LANGUAGE_NONE)): vol.In(_build_language_choices()),
                    })
                )
```

- [ ] **Step 7: Verify Python syntax**

Run: `python -c "import ast; ast.parse(open('custom_components/elevenlabs_custom_tts/config_flow.py').read()); print('OK')"`

Expected: `OK`

- [ ] **Step 8: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/config_flow.py
git commit -m "Add Language Override dropdown to voice profile forms

The dropdown offers three kinds of choices:
- blank (empty string): fall through to the Assist pipeline language
- 'auto': let ElevenLabs auto-detect from the text
- a specific language code: always force that language

The mapping helpers persist the choice in the profile dict under
the 'language' key."
```

---

## Task 6: Add UI strings for the Language Override field

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/strings.json`

- [ ] **Step 1: Read the current strings.json**

Run: `cat custom_components/elevenlabs_custom_tts/strings.json`

Locate the `add_profile` and `edit_profile` entries under `options.step`. You will add a new key to both `data` and `data_description` in each.

- [ ] **Step 2: Update the `add_profile` block**

Find this block:

```json
      "add_profile": {
        "title": "Add New Voice Profile",
        "description": "Create a new voice profile with custom settings. Voice ID can be obtained using the 'Get Voices' service.",
        "data": {
          "profile_name": "Profile Name",
          "voice": "Voice ID",
          "model_id": "Model", 
          "stability": "Stability",
          "similarity_boost": "Similarity Boost",
          "style": "Style",
          "speed": "Speed",
          "use_speaker_boost": "Speaker Boost"
        },
        "data_description": {
          "profile_name": "A unique name for this voice profile (e.g., 'Gary', 'Narrator')",
          "voice": "ElevenLabs Voice ID (use the 'Get Voices' service to find available voice IDs)",
          "model_id": "ElevenLabs model to use (e.g., eleven_turbo_v2_5, eleven_multilingual_v2)",
          "stability": "Voice stability - lower values add more variability (0.0-1.0)",
          "similarity_boost": "How closely to match the original voice - higher is more similar (0.0-1.0)",
          "style": "Style exaggeration - higher values are more expressive (0.0-1.0)",
          "speed": "Speech speed multiplier - 1.0 is normal speed (0.25-4.0)",
          "use_speaker_boost": "Enhance speaker clarity and reduce background noise"
        }
      },
```

Replace with:

```json
      "add_profile": {
        "title": "Add New Voice Profile",
        "description": "Create a new voice profile with custom settings. Voice ID can be obtained using the 'Get Voices' service.",
        "data": {
          "profile_name": "Profile Name",
          "voice": "Voice ID",
          "model_id": "Model",
          "stability": "Stability",
          "similarity_boost": "Similarity Boost",
          "style": "Style",
          "speed": "Speed",
          "use_speaker_boost": "Speaker Boost",
          "Language Override": "Language Override"
        },
        "data_description": {
          "profile_name": "A unique name for this voice profile (e.g., 'Gary', 'Narrator')",
          "voice": "ElevenLabs Voice ID (use the 'Get Voices' service to find available voice IDs)",
          "model_id": "ElevenLabs model to use (e.g., eleven_turbo_v2_5, eleven_multilingual_v2)",
          "stability": "Voice stability - lower values add more variability (0.0-1.0)",
          "similarity_boost": "How closely to match the original voice - higher is more similar (0.0-1.0)",
          "style": "Style exaggeration - higher values are more expressive (0.0-1.0)",
          "speed": "Speech speed multiplier - 1.0 is normal speed (0.25-4.0)",
          "use_speaker_boost": "Enhance speaker clarity and reduce background noise",
          "Language Override": "Leave at 'Use pipeline language' to pass through Home Assistant's Assist pipeline language. Choose 'Auto-detect' to let ElevenLabs infer the language from the text. Choose a specific language to always force it for this profile regardless of the pipeline's language."
        }
      },
```

- [ ] **Step 3: Update the `edit_profile` block**

Find this block:

```json
      "edit_profile": {
        "title": "Edit Voice Profile",
        "description": "Modify the settings for this voice profile. Voice ID can be obtained using the 'Get Voices' service.",
        "data": {
          "profile_name": "Profile Name",
          "voice": "Voice ID",
          "model_id": "Model", 
          "stability": "Stability",
          "similarity_boost": "Similarity Boost",
          "style": "Style",
          "speed": "Speed",
          "use_speaker_boost": "Speaker Boost"
        },
        "data_description": {
          "profile_name": "A unique name for this voice profile (e.g., 'Gary', 'Narrator')",
          "voice": "ElevenLabs Voice ID (use the 'Get Voices' service to find available voice IDs)",
          "model_id": "ElevenLabs model to use (e.g., eleven_turbo_v2_5, eleven_multilingual_v2)",
          "stability": "Voice stability - lower values add more variability (0.0-1.0)",
          "similarity_boost": "How closely to match the original voice - higher is more similar (0.0-1.0)",
          "style": "Style exaggeration - higher values are more expressive (0.0-1.0)",
          "speed": "Speech speed multiplier - 1.0 is normal speed (0.25-4.0)",
          "use_speaker_boost": "Enhance speaker clarity and reduce background noise"
        }
      },
```

Replace with:

```json
      "edit_profile": {
        "title": "Edit Voice Profile",
        "description": "Modify the settings for this voice profile. Voice ID can be obtained using the 'Get Voices' service.",
        "data": {
          "profile_name": "Profile Name",
          "voice": "Voice ID",
          "model_id": "Model",
          "stability": "Stability",
          "similarity_boost": "Similarity Boost",
          "style": "Style",
          "speed": "Speed",
          "use_speaker_boost": "Speaker Boost",
          "Language Override": "Language Override"
        },
        "data_description": {
          "profile_name": "A unique name for this voice profile (e.g., 'Gary', 'Narrator')",
          "voice": "ElevenLabs Voice ID (use the 'Get Voices' service to find available voice IDs)",
          "model_id": "ElevenLabs model to use (e.g., eleven_turbo_v2_5, eleven_multilingual_v2)",
          "stability": "Voice stability - lower values add more variability (0.0-1.0)",
          "similarity_boost": "How closely to match the original voice - higher is more similar (0.0-1.0)",
          "style": "Style exaggeration - higher values are more expressive (0.0-1.0)",
          "speed": "Speech speed multiplier - 1.0 is normal speed (0.25-4.0)",
          "use_speaker_boost": "Enhance speaker clarity and reduce background noise",
          "Language Override": "Leave at 'Use pipeline language' to pass through Home Assistant's Assist pipeline language. Choose 'Auto-detect' to let ElevenLabs infer the language from the text. Choose a specific language to always force it for this profile regardless of the pipeline's language."
        }
      },
```

- [ ] **Step 4: Verify the file is valid JSON**

Run: `python -c "import json; json.load(open('custom_components/elevenlabs_custom_tts/strings.json')); print('OK')"`

Expected: `OK`

- [ ] **Step 5: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/strings.json
git commit -m "Add UI strings for Language Override field"
```

---

## Task 7: Update `README.md` to document multi-language support

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Add a "Multi-Language Support" feature bullet under the Features overview**

Find this section at the top of the Features list (around line 17-22):

```markdown
### Why use this instead of the native integration?
- 🎙️ Complete voice control – Access all available voice parameters, including speed, which the native integration doesn’t support.
- 🧠 Flexible voice profiles – Define multiple voice configurations and easily switch between them in automations, actions, and Assist pipelines. No need to create separate integration instances for each voice like the native setup requires.
```

Replace with:

```markdown
### Why use this instead of the native integration?
- 🎙️ Complete voice control – Access all available voice parameters, including speed, which the native integration doesn’t support.
- 🧠 Flexible voice profiles – Define multiple voice configurations and easily switch between them in automations, actions, and Assist pipelines. No need to create separate integration instances for each voice like the native setup requires.
- 🌍 Multi-language without the UI hassle – The integration reports every ElevenLabs-supported language to Home Assistant, so it stays selectable no matter what language your Assist pipeline is set to. Voice profiles can optionally pin a specific language or use auto-detection.
```

- [ ] **Step 2: Add the Language Override option to the "Adding a New Voice Profile" list**

Find this block (around lines 87-99):

```markdown
1. In the Voice Profile Management interface, select **"Add New Voice Profile"**
2. Fill out the profile details:
   - **Profile Name**: A descriptive name for your profile (e.g., "Morgan Freeman Style")
   - **Voice ID**: The ElevenLabs voice ID to use
   - **Model**: Choose the ElevenLabs model (default: "eleven_multilingual_v2")
   - **Voice Stability**: Control voice consistency (0.0-1.0, default: 0.5)
   - **Similarity Boost**: Enhance voice similarity (0.0-1.0, default: 0.75)
   - **Style Exaggeration**: Control voice style intensity (0.0-1.0, default: 0.0)
   - **Speech Speed**: Speech rate multiplier (0.25-4.0, default: 1.0)
   - **Enable Speaker Boost**: Enhance speaker clarity (default: true)
3. Click **Submit** to save the profile
```

Replace with:

```markdown
1. In the Voice Profile Management interface, select **"Add New Voice Profile"**
2. Fill out the profile details:
   - **Profile Name**: A descriptive name for your profile (e.g., "Morgan Freeman Style")
   - **Voice ID**: The ElevenLabs voice ID to use
   - **Model**: Choose the ElevenLabs model (default: "eleven_multilingual_v2")
   - **Voice Stability**: Control voice consistency (0.0-1.0, default: 0.5)
   - **Similarity Boost**: Enhance voice similarity (0.0-1.0, default: 0.75)
   - **Style Exaggeration**: Control voice style intensity (0.0-1.0, default: 0.0)
   - **Speech Speed**: Speech rate multiplier (0.25-4.0, default: 1.0)
   - **Enable Speaker Boost**: Enhance speaker clarity (default: true)
   - **Language Override** *(optional)*: Controls how the profile picks its language. Three options:
     - *"Use pipeline language (default)"* — passes through whatever language Home Assistant sends. Best for general-purpose profiles.
     - *"Auto-detect"* — omits the `language_code` parameter entirely so ElevenLabs infers the language from the text. Ideal when your text already has a strong language signal.
     - *A specific language* — always forces that language regardless of the Assist pipeline's language. Useful when you want a "Swedish Narrator" profile that stays Swedish even in a Finnish pipeline.
3. Click **Submit** to save the profile
```

- [ ] **Step 3: Add the `language` option to the "TTS Platform Options" section**

Find this list (around lines 353-361):

```markdown
- **voice_profile** (optional): Use a saved voice profile by name (overrides individual settings)
- **voice** (optional): ElevenLabs voice ID to use (default: "21m00Tcm4TlvDq8ikWAM")
- **model_id** (optional): ElevenLabs model ID (default: "eleven_multilingual_v2") 
- **stability** (optional): Voice stability (0.0-1.0, default: 0.5)
- **similarity_boost** (optional): Similarity boost (0.0-1.0, default: 0.75)
- **style** (optional): Voice style (0.0-1.0, default: 0.0)
- **speed** (optional): Speech speed multiplier (0.25-4.0, default: 1.0)
- **use_speaker_boost** (optional): Enable speaker boost (default: true)
```

Replace with:

```markdown
- **voice_profile** (optional): Use a saved voice profile by name (overrides individual settings)
- **voice** (optional): ElevenLabs voice ID to use (default: "21m00Tcm4TlvDq8ikWAM")
- **model_id** (optional): ElevenLabs model ID (default: "eleven_multilingual_v2")
- **stability** (optional): Voice stability (0.0-1.0, default: 0.5)
- **similarity_boost** (optional): Similarity boost (0.0-1.0, default: 0.75)
- **style** (optional): Voice style (0.0-1.0, default: 0.0)
- **speed** (optional): Speech speed multiplier (0.25-4.0, default: 1.0)
- **use_speaker_boost** (optional): Enable speaker boost (default: true)
- **language** (optional): ISO 639-1 language code to enforce for this call (e.g., `"fr"`, `"de"`). Set to `"auto"` to let ElevenLabs auto-detect from the text. Overrides both the profile's Language Override and the Assist pipeline language when provided.
```

- [ ] **Step 4: Add a per-call language example under "Using Voice Profiles" or after the existing examples**

Find the last example of `tts.speak` usage in the Usage section (the "Combining voice profiles with custom options" example around lines 141-150). After its closing ` ``` `, add this new subsection:

Before:

```markdown
```yaml
service: tts.speak
data:
  entity_id: tts.elevenlabs_custom_tts
  message: "This uses the profile but with faster speed."
  media_player_entity_id: media_player.living_room_speaker
  options:
    voice_profile: "Morgan Freeman Style"
    speed: 1.5  # This overrides the profile's speed setting
```

## Usage
```

After:

```markdown
```yaml
service: tts.speak
data:
  entity_id: tts.elevenlabs_custom_tts
  message: "This uses the profile but with faster speed."
  media_player_entity_id: media_player.living_room_speaker
  options:
    voice_profile: "Morgan Freeman Style"
    speed: 1.5  # This overrides the profile's speed setting
```

### Per-Call Language Control

You can also force a language per call without using a profile, which is handy when you want a single automation to speak in different languages at runtime:

```yaml
service: tts.speak
data:
  entity_id: tts.elevenlabs_custom_tts
  message: "Bonjour, la température est de 22 degrés."
  media_player_entity_id: media_player.living_room_speaker
  options:
    voice: "21m00Tcm4TlvDq8ikWAM"
    language: "fr"  # Force French for this call only
```

Set `language: "auto"` to let ElevenLabs auto-detect the language from the text — useful when the message is generated from a template and may contain text in different languages.

## Usage
```

- [ ] **Step 5: Commit**

```bash
git add README.md
git commit -m "Document multi-language support in README

Covers: the new Language Override profile field, the per-call
language option, how the integration sidesteps HA's TTS-provider
language gating, and examples for forcing a language or using
auto-detect."
```

---

## Task 8: Create `CLAUDE.md` with architecture notes

**Files:**
- Create: `CLAUDE.md`

- [ ] **Step 1: Confirm the file does not exist**

Run: `ls CLAUDE.md 2>&1 || echo "does not exist"`

Expected: `does not exist` (or equivalent error). If the file already exists, read it first and merge the language section into its existing architecture section instead of overwriting.

- [ ] **Step 2: Create the file**

Create `CLAUDE.md` at the repository root with this exact content:

```markdown
# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Home Assistant custom integration for ElevenLabs TTS. Extends the official HA ElevenLabs integration with voice profiles, speed control, flexible voice parameter management, and multi-language support. Domain: `elevenlabs_custom_tts`.

## Validation Commands

There is no local build, lint, or test suite. Validation is done via GitHub Actions:

- **HACS validation** — runs `hacs/action@main`
- **Hassfest validation** — runs `home-assistant/actions/hassfest@master`

The `test_integration.py` at the repo root is a demo script, not an automated test.

## Architecture

Standard Home Assistant custom component under `custom_components/elevenlabs_custom_tts/`.

### Component Lifecycle

1. **`__init__.py`** — `async_setup_entry()` creates an `AsyncElevenLabs` client (via httpx), stores it in `hass.data[DOMAIN][entry_id]`, registers the `get_voices` service, and forwards setup to the TTS platform.
2. **`tts.py`** — `ElevenLabsTTSProvider(TextToSpeechEntity)`. Implements `async_get_tts_audio()` (resolves voice profiles, merges options, resolves language, builds `VoiceSettings`, calls `client.text_to_speech.convert()`) and `async_get_supported_voices()` (filters profiles by model language capability or override).
3. **`config_flow.py`** — `ElevenLabsCustomTTSConfigFlow` handles initial API key setup. `ElevenLabsOptionsFlow` manages voice profile CRUD through the HA UI. Profiles are stored in `config_entry.options["voice_profiles"]`.
4. **`const.py`** — All constants and defaults. Notable dicts: `SUPPORTED_LANGUAGES` (all 32 ElevenLabs languages) and `MODEL_LANGUAGES` (per-model language capability lookup).

### Data Storage

- **API key**: `config_entry.data`
- **Voice profiles**: `config_entry.options["voice_profiles"]` — dict keyed by profile name, each containing voice ID, model, voice settings, and an optional `language` field (`""`, `"auto"`, or an ISO 639-1 code).

### Multi-Language Handling

The integration deliberately reports every ElevenLabs-supported language as a supported language on the TTS entity. This is a workaround for Home Assistant's TTS-provider gating, which greys out providers whose `supported_languages` list doesn't contain the pipeline's language.

**Language resolution priority at TTS time** (`async_get_tts_audio`):

1. **Per-call** `options["language"]` — highest priority
2. **Profile** `language` field (if a voice profile is active)
3. **HA pipeline language** (the `language` argument) — fallback

A value of `LANGUAGE_AUTO` (`"auto"`) at any level means "omit `language_code` from the API call so ElevenLabs auto-detects from the text."

**Voice filtering** (`async_get_supported_voices`):

- Profiles with any language override (specific code or `"auto"`) are always included — the override is the user's explicit way of decoupling the profile from the pipeline language.
- Profiles without an override are included only when the profile's model's language list (from `MODEL_LANGUAGES`) contains the requested language.

### TTS Call Flow

`tts.speak` → `async_get_tts_audio(message, language, options)` → resolve voice profile → merge profile defaults with per-call overrides → resolve language (per-call → profile → pipeline) → build `VoiceSettings` → call `client.text_to_speech.convert()` (conditionally including `language_code`) → collect chunks → return `("mp3", bytes)`.

### Key Dependencies

- `elevenlabs==2.3.0` (pinned in `manifest.json`)
- Home Assistant core TTS platform (`dependencies: ["tts"]`)
- Requires HA 2023.1+
```

- [ ] **Step 3: Commit**

```bash
git add CLAUDE.md
git commit -m "Create CLAUDE.md with architecture and language-handling notes"
```

---

## Task 9: Bump integration version in `manifest.json`

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/manifest.json`

- [ ] **Step 1: Read the current manifest**

Run: `cat custom_components/elevenlabs_custom_tts/manifest.json`

Expected current version: `"0.6.3"`.

- [ ] **Step 2: Bump the version to `0.7.0`**

This is a user-visible feature addition (new config field, new TTS option, broader language support), so a minor version bump is appropriate.

Find this line:

```json
  "version": "0.6.3"
```

Replace with:

```json
  "version": "0.7.0"
```

- [ ] **Step 3: Verify the file is valid JSON**

Run: `python -c "import json; json.load(open('custom_components/elevenlabs_custom_tts/manifest.json')); print('OK')"`

Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/manifest.json
git commit -m "Bump version to 0.7.0 for multi-language support"
```

---

## Task 10: Manual end-to-end verification in a Home Assistant dev instance

This task has no code changes. It validates the whole feature before you call the plan done. Run through every scenario below and note the results.

**Prerequisites:**
- A Home Assistant dev/test instance with the integration installed (copy `custom_components/elevenlabs_custom_tts/` into its `custom_components/` directory, then restart HA).
- A valid ElevenLabs API key.
- At least one media player entity for playback.

- [ ] **Step 1: Restart HA and confirm the integration loads without errors**

Restart Home Assistant. Open Settings → System → Logs. Filter for `elevenlabs_custom_tts`.

Expected: No `ERROR` or `WARNING` entries related to the integration on startup.

- [ ] **Step 2: Verify the greyed-out fix — Finnish Assist pipeline**

Open Settings → Voice assistants → your Assist pipeline. Change its language to Finnish. Go to the Text-to-speech dropdown.

Expected: `ElevenLabs Custom TTS` is selectable (not greyed out).

Change the pipeline language back to its original value before continuing.

- [ ] **Step 3: Create a multilingual profile with no language override**

Settings → Devices & Services → ElevenLabs Custom TTS → Configure → Add New Voice Profile.

Fill:
- Profile Name: `TestDefault`
- Voice ID: any valid multilingual voice (e.g., `21m00Tcm4TlvDq8ikWAM`)
- Model: `eleven_multilingual_v2`
- Language Override: `Use pipeline language (default)` (the default)
- Leave other fields at defaults.

Submit.

Expected: Profile saves without error.

- [ ] **Step 4: Test pipeline pass-through from a French pipeline**

Temporarily set your Assist pipeline language to French. In Developer Tools → Actions, call:

```yaml
action: tts.speak
data:
  entity_id: tts.elevenlabs_custom_tts
  message: "Bonjour, ceci est un test."
  media_player_entity_id: media_player.<your_player>
  options:
    voice_profile: TestDefault
```

Expected: French audio is generated and played. In the HA logs, the language resolution debug line should show `pipeline=fr -> resolved=fr`.

Restore the Assist pipeline language afterwards.

- [ ] **Step 5: Create a profile with `Auto-detect`**

Add another voice profile:
- Profile Name: `TestAuto`
- Voice ID: same multilingual voice
- Model: `eleven_multilingual_v2`
- Language Override: `Auto-detect (ElevenLabs chooses from text)`

Submit.

Call:

```yaml
action: tts.speak
data:
  entity_id: tts.elevenlabs_custom_tts
  message: "Guten Tag, wie geht es Ihnen?"
  media_player_entity_id: media_player.<your_player>
  options:
    voice_profile: TestAuto
```

Expected: German audio plays correctly. In debug logs: `profile=auto -> resolved=auto`. The presence of `resolved=auto` confirms the code path that skips setting `language_code` (from Task 3, Step 3).

- [ ] **Step 6: Create a profile with a specific language override**

Add another voice profile:
- Profile Name: `TestSwedish`
- Voice ID: same multilingual voice
- Model: `eleven_multilingual_v2`
- Language Override: `Swedish (sv)`

Submit. Set your Assist pipeline to Finnish (a language that *doesn't* match the override).

Expected in the pipeline's voice dropdown: `TestSwedish` is listed (override profiles are always shown).

Call:

```yaml
action: tts.speak
data:
  entity_id: tts.elevenlabs_custom_tts
  message: "Hej, det här är ett test på svenska."
  media_player_entity_id: media_player.<your_player>
  options:
    voice_profile: TestSwedish
```

Expected: Swedish audio. Debug logs: `profile=sv -> resolved=sv`.

Restore the Assist pipeline language afterwards.

- [ ] **Step 7: Test the per-call `language` option**

```yaml
action: tts.speak
data:
  entity_id: tts.elevenlabs_custom_tts
  message: "Hola, esto es una prueba."
  media_player_entity_id: media_player.<your_player>
  options:
    voice: "21m00Tcm4TlvDq8ikWAM"
    language: es
```

Expected: Spanish audio. Debug logs: `per_call=es -> resolved=es`.

Then test that per-call overrides the profile:

```yaml
action: tts.speak
data:
  entity_id: tts.elevenlabs_custom_tts
  message: "Ciao, questo è un test."
  media_player_entity_id: media_player.<your_player>
  options:
    voice_profile: TestSwedish
    language: it
```

Expected: Italian audio (per-call `it` beats the profile's `sv`). Debug logs: `per_call=it profile=sv -> resolved=it`.

- [ ] **Step 8: Verify voice filtering excludes incompatible monolingual profiles**

Add another voice profile:
- Profile Name: `TestMono`
- Voice ID: same multilingual voice (it doesn't matter — the model is what's tested)
- Model: `eleven_monolingual_v1`
- Language Override: `Use pipeline language (default)`

Submit. Set your Assist pipeline to French.

Expected in the pipeline's voice dropdown: `TestMono` is NOT listed (monolingual_v1 only supports English, no override → excluded by filter).

Set pipeline to English.

Expected: `TestMono` IS listed.

Restore the Assist pipeline language afterwards.

- [ ] **Step 9: Backwards-compatibility check with an existing profile**

In the integration options, open `TestDefault` (created in Step 3). Do NOT edit anything, just submit.

Expected: Profile saves without error. `tts.speak` calls with `voice_profile: TestDefault` continue to behave exactly as before the plan was implemented (pipeline language passes through).

- [ ] **Step 10: Clean up test profiles**

Delete `TestDefault`, `TestAuto`, `TestSwedish`, and `TestMono` from the integration options.

- [ ] **Step 11: Final commit (no-op if nothing changed)**

All code changes should already be committed by previous tasks. Run:

```bash
git status
```

Expected: `nothing to commit, working tree clean`.

If there is anything uncommitted from accidental file touches during testing (e.g., log output, swap files), review and discard or commit as appropriate.

---

## Self-Review Notes

- **Spec coverage:** Every goal and file listed in the spec's "Files changed" table has a corresponding task.
- **No automated tests:** The spec explicitly calls out that this integration has no test suite; manual verification in Task 10 is the test plan.
- **Task independence:** Tasks 1–9 each target a different file or a different method within a file, allowing them to run as discrete commits. Task 10 is the integration-level validation and requires the previous nine to be in place.
- **Backwards compatibility:** Handled implicitly — `profile_data.get("language")` returns `None` for profiles that predate this change, and the resolution logic falls through to the HA pipeline language.
