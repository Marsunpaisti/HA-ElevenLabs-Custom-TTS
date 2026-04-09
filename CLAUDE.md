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
