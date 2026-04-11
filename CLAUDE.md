# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Home Assistant custom integration for ElevenLabs TTS. Extends the official HA ElevenLabs integration with voice profiles, speed control, flexible voice parameter management, and multi-language support. Domain: `elevenlabs_custom_tts`.

## Validation Commands

Local pipeline (managed by `uv`, pinned via `pyproject.toml` + `uv.lock`):

- **Lint** — `uv run ruff check .`
- **Format check** — `uv run ruff format --check .`
- **Type check** — `uv run mypy custom_components/elevenlabs_custom_tts`
- **Tests** — `uv run pytest -v` (pure-function tests only — `tests/test_const.py` and `tests/test_resolver.py`; `homeassistant` is intentionally NOT a dev dep, so anything importing `homeassistant.*` is unreachable from pytest)
- **Pre-commit (all hooks)** — `uv run pre-commit run --all-files`

CI (`.github/workflows/ci.yaml` + `validate.yaml`, run on every PR):

- **`lint-and-typecheck`** — same ruff/mypy/pytest as above
- **HACS validation** — runs `hacs/action@main`
- **Hassfest validation** — runs `home-assistant/actions/hassfest@master`

The `test_integration.py` at the repo root is a demo script, not an automated test (force-excluded from ruff in `pyproject.toml`).

## Architecture

Standard Home Assistant custom component under `custom_components/elevenlabs_custom_tts/`.

### Component Lifecycle

1. **`__init__.py`** — `async_setup_entry()` creates an `AsyncElevenLabs` client (via httpx), stores it in `hass.data[DOMAIN][entry_id]`, registers the `get_voices` service, and forwards setup to the TTS platform.
2. **`tts.py`** — `ElevenLabsTTSProvider(TextToSpeechEntity)`. Implements **both** TTS paths:
   - `async_get_tts_audio()` — one-shot: calls `client.text_to_speech.convert(...)`, accumulates chunks, returns `("mp3", audio_bytes)`.
   - `async_stream_tts_audio()` + `_process_tts_stream()` — streaming: accepts `TTSAudioRequest` with an `AsyncGenerator[str]` of text chunks from HA's conversation layer, pipelines sentence-level synthesis via `SentenceBoundaryDetector`, yields MP3 chunks straight to HA's `data_gen` consumer, threads `previous_request_ids` (up to 3) through successive stream calls for voice prosody continuity across sentence seams. Faithful port of HA core's pattern (homeassistant/core#154663, 2025-03) with a `try/finally` improvement that cancels the accumulator background task on every exit path (including `GeneratorExit`).

   Both paths call `resolver.resolve()` for profile/options/language resolution. Also implements `async_get_supported_voices()` (filters profiles by model language capability or override).
3. **`resolver.py`** — Pure helper module with no `homeassistant.*` imports. Exposes `ResolvedTTSConfig` (frozen dataclass) and `resolve()` (pure function). Single source of truth for voice/model/language/VoiceSettings/`use_request_ids` resolution, called by both TTS paths. Kept free of HA imports so tests can import it directly via pytest's `pythonpath` trick without HA core as a dev dependency.
4. **`config_flow.py`** — `ElevenLabsCustomTTSConfigFlow` handles initial API key setup. `ElevenLabsOptionsFlow` manages voice profile CRUD through the HA UI. Profiles are stored in `config_entry.options["voice_profiles"]`.
5. **`const.py`** — All constants and defaults. Notable dicts: `SUPPORTED_LANGUAGES` (all 32 ElevenLabs languages), `MODEL_LANGUAGES` (per-model language capability lookup), `MODELS_PREVIOUS_INFO_NOT_SUPPORTED` (models that reject the `previous_request_ids` streaming parameter — currently `("eleven_v3",)`), and `MAX_REQUEST_IDS = 3` (the ElevenLabs API's hard cap on the deque).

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

**One-shot (`async_get_tts_audio`):**
`tts.speak` → `async_get_tts_audio(message, language, options)` → `resolver.resolve(options, voice_profiles, default_options, pipeline_language)` → `client.text_to_speech.convert(**convert_params)` (conditionally including `language_code`, `output_format="mp3_44100_128"`) → accumulate async generator chunks → return `("mp3", bytes)`.

**Streaming (`async_stream_tts_audio`):**
HA conversation layer → `async_stream_tts_audio(TTSAudioRequest(language, options, message_gen))` → `resolver.resolve(...)` → return `TTSAudioResponse("mp3", _process_tts_stream(...))`. Then, lazily as HA pulls on `data_gen`:
1. Background task `_accumulate_sentences()` consumes `request.message_gen` and feeds chunks into `SentenceBoundaryDetector`, appending completed sentences to a shared list and signalling via `asyncio.Event`.
2. Main loop drains sentences on a `[1, 3]` schedule (first sentence alone for lowest time-to-first-audio, next three while the first plays, then all remaining together).
3. Each batch: `async with client.text_to_speech.with_raw_response.stream(**kwargs) as stream`, yield `stream.data` chunks straight to HA (zero buffering), capture `stream.headers["request-id"]` into a `deque(maxlen=MAX_REQUEST_IDS)`, pass it as `previous_request_ids` to the next batch — preserves voice prosody across seams. Gated by `resolved.use_request_ids` so excluded models gracefully skip the capture.
4. `ApiError` → `HomeAssistantError(... from exc)`. `message_gen` raising → caught in the outer `try/finally`, logged as WARNING, stream terminates cleanly (user hears the partial audio).

### Key Dependencies

- `elevenlabs==2.3.0` (pinned in `manifest.json`)
- `sentence-stream==1.2.0` (pinned in `manifest.json`; same pin as HA core's built-in elevenlabs integration)
- Home Assistant core TTS platform (`dependencies: ["tts"]`)
- **Requires HA 2025.4+** (for `TTSAudioRequest` / `TTSAudioResponse` / `async_stream_tts_audio`, introduced in HA core commit `1665d947` on 2025-03-10). Enforced via `hacs.json`'s `homeassistant` field.
