# Multi-Language Support for ElevenLabs Custom TTS

**Date:** 2026-04-09
**Status:** Design approved, pending implementation plan

## Problem

The `elevenlabs_custom_tts` integration has two language-related problems:

1. **Voice profiles have no language field.** Users cannot specify a language when creating a voice profile, even though ElevenLabs supports language-specific TTS via the `language_code` API parameter.

2. **The TTS provider is greyed out in non-English Assist pipelines.** Home Assistant's Assist pipeline checks the TTS entity's `supported_languages` list against the pipeline's configured language. The integration currently hardcodes only 16 languages in `tts.py` (`SUPPORT_LANGUAGES`). If the pipeline language isn't in that list, the provider becomes unavailable — even though ElevenLabs' multilingual models can speak the language just fine.

The user wants to (a) unlock the integration for any language HA might ask for, and (b) add per-profile language control including an explicit "auto-detect" option that lets ElevenLabs infer the language from the text.

## Goals

- Expose all ElevenLabs-supported languages to HA so the TTS provider is never greyed out.
- Let users add an optional language override when creating or editing a voice profile.
- Support three distinct behaviors: pipeline pass-through (default), ElevenLabs auto-detect, or a forced specific language.
- Add a per-call `language` TTS option so non-profile users get the same control.
- Filter the voice list shown to the Assist pipeline so it reflects each profile's model capabilities — while preserving the "override always wins" escape hatch.

## Non-goals

- Dynamic model-to-language discovery via the ElevenLabs API. The mapping will be hardcoded based on ElevenLabs' published documentation at implementation time.
- Migration of existing voice profiles. Profiles without a `language` key will implicitly behave as "not set" (pass-through).
- Automatic translation of message text. The `language_code` parameter only affects pronunciation and text normalization; it does not translate.

## Design

### Data model

Voice profiles gain one new optional field, `language`. Stored in `config_entry.options["voice_profiles"][<name>]` alongside the existing fields:

```python
{
    "voice": "21m00Tcm4TlvDq8ikWAM",
    "model_id": "eleven_multilingual_v2",
    "stability": 0.5,
    "similarity_boost": 0.75,
    "style": 0.0,
    "speed": 1.0,
    "use_speaker_boost": True,
    "apply_text_normalization": "auto",
    "language": "fr",   # NEW: absent, "auto", or an ISO 639-1 code
}
```

Three possible states:

| Stored value | Meaning |
|---|---|
| key absent or empty string | No override. Pass through whatever language HA gives us. |
| `"auto"` | Omit `language_code` from the API call so ElevenLabs auto-detects from text. |
| ISO 639-1 code (e.g. `"fr"`) | Force this language — always sent as `language_code`. |

### Constants (`const.py`)

Two new dicts and a sentinel:

```python
LANGUAGE_AUTO = "auto"

# All languages ElevenLabs supports across any of their models.
# Key: ISO 639-1 code. Value: human-readable name shown in the HA UI.
SUPPORTED_LANGUAGES = {
    "en": "English",
    "es": "Spanish",
    "fr": "French",
    # ... ~29 total, covering eleven_multilingual_v2's full language set
}

# Which languages each model supports. Used to filter the voice list
# shown to Assist pipelines so a monolingual profile doesn't appear
# for non-English pipelines.
MODEL_LANGUAGES = {
    "eleven_multilingual_v2": [<all ~29 codes>],
    "eleven_turbo_v2_5": [<subset — per ElevenLabs docs>],
    "eleven_turbo_v2": ["en"],
    "eleven_monolingual_v1": ["en"],
}
```

Exact language lists will be finalized against ElevenLabs' current documentation at implementation time.

### Config flow (`config_flow.py`)

Add a new optional "Language Override" field to both `async_step_add_profile` and `async_step_edit_profile`. The field is a dropdown with:

- `""` (empty) — default, labeled "Use pipeline language (default)"
- `"auto"` — labeled "Auto-detect (ElevenLabs chooses from text)"
- One entry per `SUPPORTED_LANGUAGES` code, labeled like `"English (en)"`

Corresponding updates:

- New key constant: `LANGUAGE_KEY = "Language Override"` at the top of the file alongside the other friendly-label constants.
- `_map_form_data_to_profile()` writes `user_input.get(LANGUAGE_KEY, "")` into `profile["language"]`.
- `_map_profile_to_form_data()` reads `profile_data.get("language", "")` into the form default.

### TTS entity (`tts.py`)

Three changes to `ElevenLabsTTSProvider`:

**1. Expand `supported_languages`.** Replace the hardcoded `SUPPORT_LANGUAGES` list with `list(SUPPORTED_LANGUAGES.keys())`. This fixes the greyed-out behavior for all ElevenLabs-supported languages.

**2. Add `"language"` to `supported_options`** so callers can pass `language` directly in a `tts.speak` call.

**3. Rewrite language resolution in `async_get_tts_audio()`.** The new priority order (highest to lowest):

```
1. Per-call `language` option from the TTS service call
2. Profile `language` field (if a profile is in use)
3. HA pipeline language (the `language` arg to async_get_tts_audio)
```

Special handling: a value of `"auto"` at any level means "omit `language_code` entirely so ElevenLabs auto-detects." The resolution logic, placed after the existing profile-merging block:

```python
# Per-call language takes precedence
per_call_lang = options.get("language")

# Profile language (read directly from profile, not from merged_options,
# so the source of each value is unambiguous)
profile_lang = None
if voice_profile_name and voice_profile_name in voice_profiles:
    profile_lang = voice_profiles[voice_profile_name].get("language")

if per_call_lang:
    resolved = per_call_lang
elif profile_lang:
    resolved = profile_lang
else:
    resolved = language  # HA pipeline language — current behavior

# Build convert_params
convert_params = {
    "text": message,
    "voice_id": voice_id,
    "model_id": model_id,
    "voice_settings": voice_settings,
    "apply_text_normalization": apply_text_normalization,
}
if resolved != LANGUAGE_AUTO:
    convert_params["language_code"] = resolved
# else: omit language_code entirely, let ElevenLabs auto-detect
```

Reading `profile_lang` directly from the profile dict (rather than from `merged_options`) keeps the data flow obvious: per-call option lives in `options`, profile setting lives in the profile. Empty strings and `None` both fall through to the next tier, which is the intended behavior (an empty override means "no override at this level").

**4. Rewrite `async_get_supported_voices(language)` filtering.** Current behavior returns every profile unfiltered. New logic:

```python
for profile_name, profile_data in voice_profiles.items():
    profile_lang = profile_data.get("language")
    model_id = profile_data.get("model_id", DEFAULT_MODEL)

    if profile_lang:
        # Specific override or "auto" — always show this profile.
        # Rationale: override exists precisely to work around HA's UI
        # gating. A "Swedish Narrator" profile should appear in the
        # Finnish pipeline and still speak Swedish.
        include = True
    else:
        # No override — check if the profile's model can handle the
        # requested language.
        model_langs = MODEL_LANGUAGES.get(model_id, [])
        include = language in model_langs

    if include:
        voices.append(Voice(voice_id=profile_name, name=profile_name))
```

### Strings (`strings.json`)

Add new entries for `add_profile` and `edit_profile` steps:

```json
{
  "data": {
    "Language Override": "Language Override"
  },
  "data_description": {
    "Language Override": "Leave blank to use the Assist pipeline's language. Choose 'Auto-detect' to let ElevenLabs infer the language from the text. Choose a specific language to force it for this profile regardless of pipeline settings."
  }
}
```

### Documentation updates

**`README.md`:**

- Add a "Multi-Language Support" subsection under Features.
- Update the "Adding a New Voice Profile" instructions to include the Language Override field.
- Add usage examples for the new per-call `language` option.
- Add a note explaining that the integration deliberately reports all ElevenLabs-supported languages so it remains selectable in any Assist pipeline language.

**`CLAUDE.md`:** (create if it doesn't exist; update if it does)

- Mention `SUPPORTED_LANGUAGES` and `MODEL_LANGUAGES` in the const.py notes.
- Document the three-tier language resolution priority in the TTS call flow section.
- Note the filtering behavior of `async_get_supported_voices()`.

## Backwards compatibility

No data migration needed:

- Existing profiles lack the `language` key. `profile_data.get("language", "")` returns `""`, which the resolution logic treats as "no override," preserving current behavior.
- Existing TTS calls without a `language` option continue to use the pipeline language exactly as they do today.
- The expanded `supported_languages` list is a strict superset of the current 16 — no existing language selection breaks.
- The `async_get_supported_voices()` filtering is stricter than before. Users with `eleven_monolingual_v1` profiles will no longer see them in non-English pipelines. This matches physical reality — those profiles never worked in other languages anyway — and is the correct behavior.

## Edge cases

- **Profile deleted mid-session:** No change in behavior; existing code already falls back to default options when a profile name isn't found.
- **Per-call `language: "auto"` passed to a profile that has a specific override:** Per-call wins, so it auto-detects.
- **ElevenLabs rejects a language code** (e.g., code sent to `eleven_monolingual_v1`): The existing `ApiError` handler catches it and logs. The model filtering in `async_get_supported_voices()` should prevent most such cases, but direct `tts.speak` calls with an explicit mismatched `model_id` + `language` combo could still produce errors. Acceptable — the user is explicitly overriding.
- **Unknown language code in a profile** (e.g. user edited storage by hand): Passed through to ElevenLabs, which returns an error. Caught by the existing handler.

## Testing approach

Manual testing in a Home Assistant dev instance (the integration has no automated test suite):

1. **Greyed-out fix:** Set Assist pipeline language to Finnish, verify `tts.elevenlabs_custom_tts` is selectable.
2. **Profile without override:** Create a multilingual profile with no language, verify pipeline language flows through.
3. **Profile with "auto":** Create a profile with `language: auto`, call `tts.speak` in English and French texts, verify both produce correct audio.
4. **Profile with specific override:** Create a "Swedish Narrator" profile with `language: sv`, verify it appears in a Finnish pipeline and produces Swedish audio.
5. **Per-call override:** Call `tts.speak` with `options: {language: "de"}`, verify `language_code: de` is sent.
6. **Voice filtering:** Create an `eleven_monolingual_v1` profile with no override, verify it does NOT appear in a French pipeline's voice list but DOES appear in an English one.
7. **Backwards compat:** Confirm an existing profile (no `language` key) behaves identically to before.

## Files changed

| File | Change |
|---|---|
| `custom_components/elevenlabs_custom_tts/const.py` | Add `LANGUAGE_AUTO`, `SUPPORTED_LANGUAGES`, `MODEL_LANGUAGES` |
| `custom_components/elevenlabs_custom_tts/config_flow.py` | Add Language Override field to add/edit profile forms, update mapping helpers |
| `custom_components/elevenlabs_custom_tts/tts.py` | Expand `supported_languages`, add `"language"` option, three-tier resolution, revised voice filtering |
| `custom_components/elevenlabs_custom_tts/strings.json` | UI strings for Language Override |
| `README.md` | Document new feature, usage examples, UI changes |
| `CLAUDE.md` | Create/update architecture notes for language handling |
