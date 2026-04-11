# Streaming TTS Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement Home Assistant's optional `async_stream_tts_audio` on the ElevenLabs Custom TTS entity so the media player starts playing audio as soon as the first sentence is synthesized (instead of waiting for the full MP3), and so LLM token streams can be pipelined into TTS.

**Architecture:** Port HA core's sentence-pipelined streaming pattern (homeassistant/core#154663, Oct 2025) and adapt it to this integration's profile/options/language model. Pure-function `resolver.py` module holds the shared profile/options/language resolution logic used by both the existing one-shot `async_get_tts_audio` and the new streaming method, so the resolver is unit-testable in pytest without `homeassistant.*` as a dev dependency. Streaming loop uses `client.text_to_speech.with_raw_response.stream(...)` per sentence batch with `previous_request_ids` for prosody continuity across seams.

**Tech Stack:** Python 3.13, `elevenlabs==2.3.0` (pinned, no bump), `sentence-stream==1.2.0` (new dep, matches HA core), Home Assistant `TextToSpeechEntity` / `TTSAudioRequest` / `TTSAudioResponse`, pytest for resolver tests, ruff/mypy/hassfest for CI.

**Spec:** `docs/superpowers/specs/2026-04-11-streaming-tts-design.md`

---

## File Structure

```
custom_components/elevenlabs_custom_tts/
├── __init__.py       unchanged
├── config_flow.py    unchanged
├── const.py          MODIFIED: add MAX_REQUEST_IDS and MODELS_PREVIOUS_INFO_NOT_SUPPORTED
├── manifest.json     MODIFIED: add sentence-stream dep, bump version 0.7.0 -> 0.8.0
├── resolver.py       NEW: ResolvedTTSConfig dataclass + resolve() function, no HA imports
└── tts.py            MODIFIED: refactor async_get_tts_audio to use resolver;
                      ADD async_stream_tts_audio + _process_tts_stream

tests/
└── test_resolver.py  NEW: pure-function unit tests for resolver.resolve()

pyproject.toml        MODIFIED: add sentence-stream==1.2.0 to [project] dependencies
```

**Design rules baked into this structure:**

- `resolver.py` imports from `.const` and `elevenlabs` only. No `homeassistant.*` imports. This is what makes it testable via the existing `pythonpath = ["custom_components/elevenlabs_custom_tts"]` pytest trick.
- `tts.py` is the only file that touches HA APIs. Both TTS methods call `resolver.resolve(...)` and then do their thing with the returned `ResolvedTTSConfig`.
- `tests/test_resolver.py` imports `resolver` and `const` directly. It does NOT import `tts` (which would pull in `homeassistant.*`).

---

## Task 1: Add `sentence-stream` dependency

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/manifest.json`
- Modify: `pyproject.toml:9-11`

- [ ] **Step 1: Add `sentence-stream==1.2.0` to `manifest.json` `requirements`**

Current content (line 12):
```json
  "requirements": ["elevenlabs==2.3.0"],
```

Replace with:
```json
  "requirements": ["elevenlabs==2.3.0", "sentence-stream==1.2.0"],
```

- [ ] **Step 2: Add `sentence-stream==1.2.0` to `pyproject.toml` `[project] dependencies`**

Current content (lines 9-11):
```toml
dependencies = [
    "elevenlabs==2.3.0",
]
```

Replace with:
```toml
dependencies = [
    "elevenlabs==2.3.0",
    "sentence-stream==1.2.0",
]
```

- [ ] **Step 3: Run `uv sync` and verify resolution**

Run: `uv sync`
Expected: sentence-stream pulled in without errors. `uv.lock` updates to include it.

- [ ] **Step 4: Verify the package imports**

Run: `uv run python -c "from sentence_stream import SentenceBoundaryDetector; print(SentenceBoundaryDetector.__name__)"`
Expected output: `SentenceBoundaryDetector`

- [ ] **Step 5: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/manifest.json pyproject.toml uv.lock
git commit -m "Add sentence-stream dependency for streaming TTS

Required by the upcoming async_stream_tts_audio implementation which
uses SentenceBoundaryDetector to split streaming LLM text into sentence
batches for pipelined synthesis. Pin matches Home Assistant core's
built-in elevenlabs integration (homeassistant/components/elevenlabs/
manifest.json), which uses the same approach."
```

---

## Task 2: Add streaming constants to `const.py`

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/const.py:131` (append at end)
- Modify: `tests/test_const.py` (new test case)

- [ ] **Step 1: Write failing test for the new constants**

Add to the end of `tests/test_const.py`:

```python
def test_max_request_ids_is_three() -> None:
    """Matches HA core's ElevenLabs integration for previous_request_ids."""
    assert const.MAX_REQUEST_IDS == 3


def test_models_previous_info_not_supported_is_tuple() -> None:
    """Models that don't accept previous_request_ids on streaming endpoint.

    Currently only eleven_v3 per HA core's list; mirror it so graceful
    degradation stays in lockstep with upstream.
    """
    excluded = const.MODELS_PREVIOUS_INFO_NOT_SUPPORTED
    assert isinstance(excluded, tuple)
    assert "eleven_v3" in excluded
    # All our profile-selectable models MUST support previous_request_ids
    our_models = set(const.MODEL_LANGUAGES.keys())
    assert not (our_models & set(excluded)), (
        f"Profile models {our_models & set(excluded)} are on the "
        "exclusion list — streaming continuity will silently degrade"
    )
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_const.py -v`
Expected: `test_max_request_ids_is_three` and `test_models_previous_info_not_supported_is_tuple` fail with `AttributeError: module 'const' has no attribute 'MAX_REQUEST_IDS'` (or `MODELS_PREVIOUS_INFO_NOT_SUPPORTED`).

- [ ] **Step 3: Add the constants to `const.py`**

Append to `custom_components/elevenlabs_custom_tts/const.py` (after `MODEL_LANGUAGES`):

```python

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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_const.py -v`
Expected: all 9 tests pass (7 existing + 2 new).

- [ ] **Step 5: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/const.py tests/test_const.py
git commit -m "Add MAX_REQUEST_IDS and MODELS_PREVIOUS_INFO_NOT_SUPPORTED constants

Mirror HA core's const.py for the streaming TTS path. MAX_REQUEST_IDS
caps the previous_request_ids deque (ElevenLabs API hard limit of 3).
MODELS_PREVIOUS_INFO_NOT_SUPPORTED lists models that don't accept that
parameter — currently just eleven_v3 — so the streaming loop can skip
request-id capture for those models and fall back to stateless per-
batch streaming instead of blowing up with an API error. The test
includes a drift guard: all our profile-selectable models must stay
OFF the exclusion list."
```

---

## Task 3: Create `resolver.py` skeleton

**Files:**
- Create: `custom_components/elevenlabs_custom_tts/resolver.py`

- [ ] **Step 1: Create the resolver module**

Create `custom_components/elevenlabs_custom_tts/resolver.py` with:

```python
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

from .const import (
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
    raise NotImplementedError
```

- [ ] **Step 2: Verify the module imports**

Run: `uv run python -c "from resolver import ResolvedTTSConfig, resolve; print(ResolvedTTSConfig.__name__, resolve.__name__)"`

(This works because `pyproject.toml` sets `pythonpath = ["custom_components/elevenlabs_custom_tts"]`.)

Expected output: `ResolvedTTSConfig resolve`

- [ ] **Step 3: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/resolver.py
git commit -m "Add resolver module skeleton

Pure helper with no homeassistant.* imports. Holds ResolvedTTSConfig
dataclass and the resolve() function stub. Both tts.py methods will
delegate profile/options/language resolution here so (a) the logic
has one source of truth and (b) the resolver can be unit-tested in
pytest without installing HA core as a dev dependency. Subsequent
tasks implement resolve() via TDD."
```

---

## Task 4: Implement resolver default-options path (TDD)

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/resolver.py`
- Create: `tests/test_resolver.py`

- [ ] **Step 1: Create `tests/test_resolver.py` with a shared defaults fixture and the first failing test**

```python
"""Unit tests for resolver.resolve() — pure function, no HA imports."""

from __future__ import annotations

import pytest
from elevenlabs import VoiceSettings

import resolver
from resolver import ResolvedTTSConfig


# Mirrors ElevenLabsTTSProvider.default_options in tts.py — the values
# don't have to be identical to production, just internally consistent
# so the tests exercise the merging logic against a known baseline.
DEFAULTS = {
    "voice": "default_voice_id",
    "model_id": "eleven_multilingual_v2",
    "stability": 0.5,
    "similarity_boost": 0.75,
    "style": 0.0,
    "speed": 1.0,
    "use_speaker_boost": True,
    "apply_text_normalization": "auto",
}


def test_no_profile_no_options_uses_defaults_with_pipeline_language() -> None:
    result = resolver.resolve(
        options={},
        voice_profiles={},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.voice_id == "default_voice_id"
    assert result.model_id == "eleven_multilingual_v2"
    assert result.voice_settings.stability == 0.5
    assert result.voice_settings.similarity_boost == 0.75
    assert result.voice_settings.style == 0.0
    assert result.voice_settings.speed == 1.0
    assert result.voice_settings.use_speaker_boost is True
    assert result.apply_text_normalization == "auto"
    assert result.language_code == "en"
    assert result.use_request_ids is True  # multilingual_v2 supports it
    assert result.profile_name is None
```

- [ ] **Step 2: Run the test and verify it fails**

Run: `uv run pytest tests/test_resolver.py -v`
Expected: fails with `NotImplementedError` from the stub.

- [ ] **Step 3: Implement the default-options path in `resolver.py`**

Replace the body of `resolve()` (the `raise NotImplementedError` line) with:

```python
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
```

- [ ] **Step 4: Run the test and verify it passes**

Run: `uv run pytest tests/test_resolver.py -v`
Expected: `test_no_profile_no_options_uses_defaults_with_pipeline_language` passes.

- [ ] **Step 5: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/resolver.py tests/test_resolver.py
git commit -m "resolver: implement default-options fall-through path

First TDD cycle. When there is no profile and no per-call overrides,
resolve() merges the default options (voice, model, voice settings)
and returns the pipeline language as-is. Covers the simplest happy
path; subsequent cycles layer on profile lookup, three-tier language
resolution, LANGUAGE_AUTO handling, and use_request_ids gating."
```

---

## Task 5: Add profile lookup to resolver (TDD)

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/resolver.py`
- Modify: `tests/test_resolver.py`

- [ ] **Step 1: Write failing tests for the three profile-lookup code paths**

Append to `tests/test_resolver.py`:

```python
# Shared sample profile used across multiple tests.
NARRATOR_SV = {
    "voice": "sv_voice_id",
    "model_id": "eleven_multilingual_v2",
    "stability": 0.7,
    "similarity_boost": 0.8,
    "style": 0.1,
    "speed": 1.2,
    "use_speaker_boost": True,
    "apply_text_normalization": "on",
    "language": "sv",
}


def test_explicit_voice_profile_uses_profile_settings() -> None:
    result = resolver.resolve(
        options={"voice_profile": "NarratorSv"},
        voice_profiles={"NarratorSv": NARRATOR_SV},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.voice_id == "sv_voice_id"
    assert result.voice_settings.stability == 0.7
    assert result.voice_settings.speed == 1.2
    assert result.apply_text_normalization == "on"
    assert result.profile_name == "NarratorSv"


def test_options_voice_matching_profile_name_uses_profile_settings() -> None:
    """Assist pipeline passes the selected profile through as options['voice']."""
    result = resolver.resolve(
        options={"voice": "NarratorSv"},
        voice_profiles={"NarratorSv": NARRATOR_SV},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.voice_id == "sv_voice_id"
    assert result.profile_name == "NarratorSv"


def test_options_voice_not_matching_profile_falls_through_to_raw_id() -> None:
    """When options['voice'] is a raw voice ID (no profile match), it
    overrides the default voice ID and we skip the profile branch."""
    result = resolver.resolve(
        options={"voice": "raw_voice_from_assist"},
        voice_profiles={"NarratorSv": NARRATOR_SV},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.voice_id == "raw_voice_from_assist"
    assert result.profile_name is None
    # Other fields still come from DEFAULTS
    assert result.voice_settings.stability == 0.5
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `uv run pytest tests/test_resolver.py -v`
Expected: the three new tests fail because `resolve()` currently ignores `voice_profiles` and always takes the default branch.

- [ ] **Step 3: Add profile lookup to `resolve()`**

Replace the current body of `resolve()` with:

```python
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

    profile_data: Mapping[str, Any] | None = None
    if profile_name and profile_name in voice_profiles:
        profile_data = voice_profiles[profile_name]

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
        profile_name=profile_name,
    )
```

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_resolver.py -v`
Expected: all four tests pass (1 default + 3 profile).

- [ ] **Step 5: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/resolver.py tests/test_resolver.py
git commit -m "resolver: add profile lookup (explicit and voice-matches-profile)

Second TDD cycle. resolve() now honours options['voice_profile'] as
the primary profile key, and falls back to options['voice'] matching
a profile name for the Assist-pipeline-passes-voice-through path.
When a profile is active, profile values are authoritative — per-call
options are not merged in (language will be handled separately in a
later cycle). Raw voice IDs that don't match any profile fall through
to the default-options branch and override only the voice_id."
```

---

## Task 6: Add three-tier language resolution (TDD)

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/resolver.py`
- Modify: `tests/test_resolver.py`

- [ ] **Step 1: Write failing tests for the language priority**

Append to `tests/test_resolver.py`:

```python
def test_per_call_language_wins_over_profile_and_pipeline() -> None:
    result = resolver.resolve(
        options={"voice_profile": "NarratorSv", "language": "de"},
        voice_profiles={"NarratorSv": NARRATOR_SV},  # profile lang = "sv"
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.language_code == "de"


def test_profile_language_wins_over_pipeline_when_no_per_call() -> None:
    result = resolver.resolve(
        options={"voice_profile": "NarratorSv"},
        voice_profiles={"NarratorSv": NARRATOR_SV},  # profile lang = "sv"
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.language_code == "sv"


def test_pipeline_language_used_when_nothing_else_set() -> None:
    result = resolver.resolve(
        options={},
        voice_profiles={},
        default_options=DEFAULTS,
        pipeline_language="fi",
    )
    assert result.language_code == "fi"
```

- [ ] **Step 2: Run tests and verify they fail**

Run: `uv run pytest tests/test_resolver.py -v`
Expected: `test_per_call_language_wins...` and `test_profile_language_wins...` fail (they return "en" because language resolution currently only uses `pipeline_language`). The third test already passes from Task 4.

- [ ] **Step 3: Implement three-tier language resolution**

In `resolver.py`, replace this block in `resolve()`:

```python
    language_code: str | None = pipeline_language
    if language_code == LANGUAGE_AUTO:
        language_code = None
```

with:

```python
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

    language_code: str | None = resolved_lang
    if language_code == LANGUAGE_AUTO:
        language_code = None
```

- [ ] **Step 4: Run tests and verify they pass**

Run: `uv run pytest tests/test_resolver.py -v`
Expected: all seven tests pass (1 default + 3 profile + 3 language).

- [ ] **Step 5: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/resolver.py tests/test_resolver.py
git commit -m "resolver: add three-tier language resolution

Third TDD cycle. Priority is per-call options['language'] → profile
'language' field → pipeline_language. The profile language is read
directly from profile_data, not from the merged dict — if we read
from merged, per-call language overrides would silently break when a
profile is active (since profile values otherwise shadow per-call
values). This matches the comment and logic in the current tts.py
async_get_tts_audio inline resolution."
```

---

## Task 7: Add `LANGUAGE_AUTO` and empty-string sentinel handling (TDD)

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/resolver.py`
- Modify: `tests/test_resolver.py`

- [ ] **Step 1: Write failing tests for `LANGUAGE_AUTO` and empty-string**

Append to `tests/test_resolver.py`:

```python
def test_per_call_language_auto_collapses_to_none() -> None:
    result = resolver.resolve(
        options={"language": "auto"},
        voice_profiles={},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.language_code is None


def test_profile_language_auto_collapses_to_none() -> None:
    auto_profile = {**NARRATOR_SV, "language": "auto"}
    result = resolver.resolve(
        options={"voice_profile": "Auto"},
        voice_profiles={"Auto": auto_profile},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.language_code is None


def test_profile_empty_string_language_falls_through_to_pipeline() -> None:
    """Empty string at the profile level is the 'no override' sentinel
    used by config_flow.py — it means 'pass through pipeline language',
    NOT 'omit language_code'."""
    no_override_profile = {**NARRATOR_SV, "language": ""}
    result = resolver.resolve(
        options={"voice_profile": "NoOverride"},
        voice_profiles={"NoOverride": no_override_profile},
        default_options=DEFAULTS,
        pipeline_language="fr",
    )
    assert result.language_code == "fr"
```

- [ ] **Step 2: Run tests and verify results**

Run: `uv run pytest tests/test_resolver.py -v`
Expected:
- `test_per_call_language_auto_collapses_to_none` passes (the existing `LANGUAGE_AUTO` check on `language_code` handles this at the per-call tier by falling through the `if per_call_lang:` check because `"auto"` is truthy, then getting converted via the final `if language_code == LANGUAGE_AUTO` line).
- `test_profile_language_auto_collapses_to_none` passes for the same reason.
- `test_profile_empty_string_language_falls_through_to_pipeline` **fails** — the current resolution has `if per_call_lang: ... elif profile_lang: ...`. Empty string is falsy so it should already fall through to pipeline. Confirm this actually passes or not.

ACTUALLY: Let's trace through. `profile_lang = ""` → `elif profile_lang:` is False → `resolved_lang = pipeline_language = "fr"`. That passes.

Run it and confirm — the expectation above may need adjustment.

If all three pass already from Task 6's implementation, skip Steps 3-4 and commit under Task 7 as pure test additions (regression guards).

If any fail, the implementation needs adjustment per the error messages.

- [ ] **Step 3: Implementation if needed**

Based on the trace above, no implementation change should be needed — the existing truthy-check already handles the empty-string case, and the final `if language_code == LANGUAGE_AUTO` line handles `"auto"` at any tier.

If a test fails, fix the resolver until it passes. No speculative code.

- [ ] **Step 4: Re-run tests and verify they pass**

Run: `uv run pytest tests/test_resolver.py -v`
Expected: all ten tests pass.

- [ ] **Step 5: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/resolver.py tests/test_resolver.py
git commit -m "resolver: regression tests for LANGUAGE_AUTO and empty-string sentinels

LANGUAGE_AUTO at any priority tier collapses to language_code=None
(caller must omit language_code so ElevenLabs auto-detects from the
text). Empty-string at the profile level is the 'no override' sentinel
written by config_flow.py when the user leaves the Language Override
dropdown at 'Use pipeline language (default)' — it falls through to
the next tier, it does NOT become None. These were covered by the
per-call truthy checks + the final LANGUAGE_AUTO->None conversion
already in place, but the tests pin the behaviour explicitly so
future refactors can't silently break it."
```

---

## Task 8: Add `use_request_ids` gating for excluded models (TDD)

**Files:**
- Modify: `tests/test_resolver.py`

- [ ] **Step 1: Write failing tests for `use_request_ids`**

Append to `tests/test_resolver.py`:

```python
def test_use_request_ids_true_for_multilingual_v2() -> None:
    result = resolver.resolve(
        options={},
        voice_profiles={},
        default_options=DEFAULTS,  # model_id = eleven_multilingual_v2
        pipeline_language="en",
    )
    assert result.use_request_ids is True


def test_use_request_ids_false_for_excluded_model() -> None:
    """eleven_v3 is the only currently-excluded model. The resolver must
    handle it defensively even though our profile dropdown never offers
    it — future ElevenLabs models may join the exclusion list."""
    v3_profile = {
        "voice": "v3_voice",
        "model_id": "eleven_v3",
        "stability": 0.5,
        "similarity_boost": 0.75,
        "style": 0.0,
        "speed": 1.0,
        "use_speaker_boost": True,
        "apply_text_normalization": "auto",
        "language": "",
    }
    result = resolver.resolve(
        options={"voice_profile": "V3"},
        voice_profiles={"V3": v3_profile},
        default_options=DEFAULTS,
        pipeline_language="en",
    )
    assert result.use_request_ids is False
```

- [ ] **Step 2: Run tests and verify they pass**

Run: `uv run pytest tests/test_resolver.py -v`
Expected: both tests pass immediately — the `use_request_ids = model_id not in MODELS_PREVIOUS_INFO_NOT_SUPPORTED` line added in Task 4 already handles this.

- [ ] **Step 3: Commit**

No implementation change; this task is purely additional test coverage.

```bash
git add tests/test_resolver.py
git commit -m "resolver: regression tests for use_request_ids model gating

Confirms use_request_ids is True for profile-selectable models like
eleven_multilingual_v2 and False for excluded models like eleven_v3.
Pins behaviour so future changes to MODELS_PREVIOUS_INFO_NOT_SUPPORTED
or to the resolver gate cannot silently break streaming continuity
handling."
```

---

## Task 9: Add unknown-profile warning + fallback (TDD)

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/resolver.py`
- Modify: `tests/test_resolver.py`

- [ ] **Step 1: Write failing test for the unknown-profile case**

Append to `tests/test_resolver.py`:

```python
def test_unknown_voice_profile_logs_warning_and_falls_back_to_defaults(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("WARNING", logger="resolver"):
        result = resolver.resolve(
            options={"voice_profile": "DoesNotExist"},
            voice_profiles={"NarratorSv": NARRATOR_SV},
            default_options=DEFAULTS,
            pipeline_language="en",
        )
    # Falls back to DEFAULTS — the voice_profile named DoesNotExist is
    # not in voice_profiles, so we treat it like "no profile".
    assert result.voice_id == "default_voice_id"
    assert result.profile_name is None
    # A warning was logged mentioning the missing profile name
    assert any(
        "DoesNotExist" in rec.message for rec in caplog.records
    ), f"expected a warning mentioning 'DoesNotExist', got: {caplog.records}"
```

- [ ] **Step 2: Run the test and verify it fails**

Run: `uv run pytest tests/test_resolver.py::test_unknown_voice_profile_logs_warning_and_falls_back_to_defaults -v`
Expected: fails on the warning-assertion (no warning is currently logged — the resolver silently falls through when `profile_name not in voice_profiles`).

- [ ] **Step 3: Add the warning log in `resolve()`**

In `resolver.py`, find this section:

```python
    profile_data: Mapping[str, Any] | None = None
    if profile_name and profile_name in voice_profiles:
        profile_data = voice_profiles[profile_name]
```

Replace with:

```python
    profile_data: Mapping[str, Any] | None = None
    if profile_name:
        if profile_name in voice_profiles:
            profile_data = voice_profiles[profile_name]
        else:
            _LOGGER.warning(
                "Voice profile '%s' not found in profiles %s, "
                "using default options",
                profile_name,
                list(voice_profiles.keys()),
            )
```

- [ ] **Step 4: Run all resolver tests and verify they pass**

Run: `uv run pytest tests/test_resolver.py -v`
Expected: all twelve tests pass.

- [ ] **Step 5: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/resolver.py tests/test_resolver.py
git commit -m "resolver: warn on unknown voice_profile and fall back to defaults

Mirrors the current tts.py behaviour (ElevenLabsTTSProvider logs a
warning then merges defaults+options when the explicit voice_profile
name is not found). Resolver is total — never raises on unknown
profile — so the streaming path can rely on it returning a usable
ResolvedTTSConfig for every input."
```

---

## Task 10: Refactor `async_get_tts_audio` to use the resolver

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/tts.py:188-338`

This task has NO automated tests — the one-shot method invokes `homeassistant.*` APIs that pytest cannot load. Rely on ruff, mypy, hassfest (in CI), and a Task 14 manual smoke test.

- [ ] **Step 1: Replace the inline resolution in `async_get_tts_audio`**

In `custom_components/elevenlabs_custom_tts/tts.py`, first add the import near the other local imports at the top:

```python
from . import resolver
```

Find this block (currently `tts.py:188-287` in the pre-change file — the whole inline resolution from method entry up to and including the `voice_settings = VoiceSettings(...)` construction):

```python
    async def async_get_tts_audio(
        self, message: str, language: str, options: dict[str, Any] | None = None
    ) -> TtsAudioType:
        """Load TTS audio file from ElevenLabs."""
        _LOGGER.debug("TTS request received for message length: %d", len(message))
        _LOGGER.debug("Language: %s", language)
        _LOGGER.debug("Options: %s", options)

        if options is None:
            options = {}

        # Get voice profiles from config entry
        voice_profiles = self._config_entry.options.get("voice_profiles", {})

        # Check if voice_profile is explicitly provided
        voice_profile_name = options.get("voice_profile")

        # ... (all the way through) ...

        voice_settings = VoiceSettings(
            stability=stability,
            similarity_boost=similarity_boost,
            style=style,
            use_speaker_boost=use_speaker_boost,
            speed=speed,
        )
```

Replace with:

```python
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
```

- [ ] **Step 2: Update the `convert_params` block to use `resolved`**

Find the block:

```python
        try:
            with async_timeout.timeout(30):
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
                if resolved_language != LANGUAGE_AUTO:
                    convert_params["language_code"] = resolved_language
```

Replace with:

```python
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
```

- [ ] **Step 3: Update the success-log message to reference `resolved`**

Find:

```python
                _LOGGER.info(
                    "Successfully generated %d bytes of audio for voice %s%s",
                    len(audio_bytes),
                    voice_id,
                    f" using profile '{voice_profile_name}'"
                    if voice_profile_name
                    else "",
                )
```

Replace with:

```python
                _LOGGER.info(
                    "Successfully generated %d bytes of audio for voice %s%s",
                    len(audio_bytes),
                    resolved.voice_id,
                    f" using profile '{resolved.profile_name}'"
                    if resolved.profile_name
                    else "",
                )
```

- [ ] **Step 4: Remove now-unused imports**

At the top of `tts.py`, remove the import of `ATTR_LANGUAGE`, `LANGUAGE_AUTO` from `.const` — they're no longer referenced in this file because resolver owns them. Also remove `VoiceSettings` from the elevenlabs import if it's no longer referenced directly in tts.py after this change.

Check the current import block:

```python
from elevenlabs import VoiceSettings
...
from .const import (
    ATTR_LANGUAGE,
    DEFAULT_APPLY_TEXT_NORMALIZATION,
    DEFAULT_MODEL,
    DEFAULT_SIMILARITY_BOOST,
    DEFAULT_SPEED,
    DEFAULT_STABILITY,
    DEFAULT_STYLE,
    DEFAULT_USE_SPEAKER_BOOST,
    DOMAIN,
    LANGUAGE_AUTO,
    MODEL_LANGUAGES,
    SUPPORTED_LANGUAGES,
)
```

After the refactor, `tts.py` no longer constructs `VoiceSettings`, no longer reads `ATTR_LANGUAGE`, and no longer compares against `LANGUAGE_AUTO`. But `MODEL_LANGUAGES`, `SUPPORTED_LANGUAGES`, `DEFAULT_*` constants, and `DOMAIN` are still used.

Remove `VoiceSettings`, `ATTR_LANGUAGE`, and `LANGUAGE_AUTO` from the imports. Leave the rest alone.

- [ ] **Step 5: Verify ruff and mypy pass**

Run: `uv run ruff check custom_components/elevenlabs_custom_tts/tts.py`
Expected: no errors (in particular, no F401 unused-import errors).

Run: `uv run mypy custom_components/elevenlabs_custom_tts`
Expected: no errors. If mypy complains about `convert_params` type narrowing, annotate it as `dict[str, Any]` as shown in Step 2.

Run: `uv run ruff format --check custom_components/elevenlabs_custom_tts/tts.py`
Expected: no formatting diffs.

- [ ] **Step 6: Verify existing tests still pass**

Run: `uv run pytest -v`
Expected: all 12 resolver tests plus all 9 const tests pass (the refactor introduced no new tests; it just swaps the implementation).

- [ ] **Step 7: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/tts.py
git commit -m "tts: delegate profile/language resolution to resolver.resolve

No behaviour change — just moves the inline resolution logic in
async_get_tts_audio to the new resolver module. Reasons: (1) the
streaming method added in the next task must use identical resolution,
so factoring it out creates a single source of truth; (2) the resolver
is unit-testable in pytest (no homeassistant.* imports) while the
streaming loop is not, so all behavioural coverage flows through the
resolver tests already added in Tasks 4-9. The net diff in tts.py is
~60 fewer lines and three fewer imports (VoiceSettings, ATTR_LANGUAGE,
LANGUAGE_AUTO are now owned by resolver.py)."
```

---

## Task 11: Add `async_stream_tts_audio` and `_process_tts_stream`

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/tts.py`

This is the largest single change. It adds the streaming method alongside the one-shot method, both sharing the resolver. No automated tests — validated via the resolver tests (already passing), hassfest, ruff, mypy, and Task 14 manual smoke test.

- [ ] **Step 1: Add new imports at the top of `tts.py`**

Add to the top-of-file imports block:

```python
import asyncio
import contextlib
from collections import deque
from collections.abc import AsyncGenerator

from homeassistant.components.tts import (
    TextToSpeechEntity,
    TTSAudioRequest,
    TTSAudioResponse,
    TtsAudioType,
    Voice,
)
from homeassistant.exceptions import HomeAssistantError
from sentence_stream import SentenceBoundaryDetector
```

Merge with existing imports — `TextToSpeechEntity`, `TtsAudioType`, and `Voice` are already imported from `homeassistant.components.tts`; just add `TTSAudioRequest` and `TTSAudioResponse` to that tuple. The `asyncio`, `contextlib`, `collections.deque`, `AsyncGenerator`, `HomeAssistantError`, and `SentenceBoundaryDetector` imports are new.

Also import `MAX_REQUEST_IDS` from `.const`:

```python
from .const import (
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
```

And import the `ResolvedTTSConfig` type alongside the `resolver` module:

```python
from . import resolver
from .resolver import ResolvedTTSConfig
```

- [ ] **Step 2: Add `async_stream_tts_audio` to the entity class**

Add the new method immediately after `async_get_tts_audio`:

```python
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
```

- [ ] **Step 3: Add `_process_tts_stream` to the entity class**

Add immediately after `async_stream_tts_audio`:

```python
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

        _LOGGER.debug(
            "Starting streaming TTS with base params: %s", base_stream_params
        )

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
                        async with (
                            self._client.text_to_speech.with_raw_response.stream(
                                **kwargs
                            ) as stream
                        ):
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
            with contextlib.suppress(asyncio.CancelledError):
                await accumulator_task
```

- [ ] **Step 4: Verify ruff passes**

Run: `uv run ruff check custom_components/elevenlabs_custom_tts/tts.py`
Expected: no errors. If ruff complains about unused imports, remove them.

Run: `uv run ruff format --check custom_components/elevenlabs_custom_tts/tts.py`
Expected: no formatting diffs. If there are, run `uv run ruff format custom_components/elevenlabs_custom_tts/tts.py` and re-check.

- [ ] **Step 5: Verify mypy passes**

Run: `uv run mypy custom_components/elevenlabs_custom_tts`
Expected: no errors. Likely gotchas:
- mypy may not know `TTSAudioRequest`/`TTSAudioResponse` because they come from `homeassistant.*` (which we ignore-missing-imports). If it complains, check the override section in `pyproject.toml` is still `homeassistant.*`.
- `AsyncGenerator[bytes]` may need `AsyncGenerator[bytes, None]` on older mypy versions; prefer the one-arg form and only fall back if mypy rejects it.
- `sentence_stream` may not have a published typestub. If mypy complains, add `sentence_stream` to the `ignore_missing_imports` override in `pyproject.toml`:

  ```toml
  [[tool.mypy.overrides]]
  module = [
      "homeassistant.*",
      "voluptuous",
      "async_timeout",
      "sentence_stream",
  ]
  ignore_missing_imports = true
  ```

- [ ] **Step 6: Verify all tests still pass**

Run: `uv run pytest -v`
Expected: 12 resolver tests + 9 const tests = 21 tests pass. No new automated tests (the streaming method is validated via the resolver tests and manual smoke test).

- [ ] **Step 7: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/tts.py pyproject.toml
git commit -m "tts: implement async_stream_tts_audio with sentence pipelining

Adds the optional Home Assistant streaming TTS method alongside the
existing one-shot async_get_tts_audio. Both call resolver.resolve()
for identical profile/language/options handling; the streaming method
then drives _process_tts_stream — a port of HA core's sentence-
pipelined streaming loop (homeassistant/core#154663).

Key mechanics:
- SentenceBoundaryDetector from the sentence-stream package splits
  request.message_gen chunks into sentences.
- A background task (hass.async_create_background_task) accumulates
  sentences; the synth loop wakes on an asyncio.Event handshake.
- Schedule [1, 3] then batch: the first sentence goes immediately
  (lowest time-to-first-audio), the next three while it plays, then
  all remaining sentences together.
- Each batch calls client.text_to_speech.with_raw_response.stream(...)
  as an async context manager, yields stream.data chunks straight to
  HA's data_gen consumer (zero output-side buffering), then captures
  stream.headers['request-id'] into a deque(maxlen=MAX_REQUEST_IDS)
  and passes it as previous_request_ids to the next batch. This is
  what preserves voice prosody across sentence seams.
- MODELS_PREVIOUS_INFO_NOT_SUPPORTED gates the request-id capture so
  unsupported models (currently only eleven_v3) still stream, just
  without continuity.
- try/finally around the synth loop guarantees the accumulator task
  is cancelled on any exit path, including GeneratorExit from an HA
  consumer stopping playback early — a small improvement over HA
  core which only cancels inside the ApiError branch.

See docs/superpowers/specs/2026-04-11-streaming-tts-design.md for
the full design rationale, error-handling table, and departures from
HA core."
```

---

## Task 12: Bump manifest version

**Files:**
- Modify: `custom_components/elevenlabs_custom_tts/manifest.json`

- [ ] **Step 1: Bump version 0.7.0 → 0.8.0**

Current `manifest.json` line 13:
```json
  "version": "0.7.0"
```

Replace with:
```json
  "version": "0.8.0"
```

- [ ] **Step 2: Commit**

```bash
git add custom_components/elevenlabs_custom_tts/manifest.json
git commit -m "Bump version to 0.8.0 for streaming TTS

Minor bump reflects the new async_stream_tts_audio feature. No
breaking changes to profile storage, options, or the one-shot
async_get_tts_audio method — existing configs continue to work
unchanged; streaming is a pure addition HA will prefer over one-shot
when the caller provides a streamed message generator."
```

---

## Task 13: Full local CI verification

**Files:** none (verification only)

- [ ] **Step 1: Run ruff check**

Run: `uv run ruff check .`
Expected: `All checks passed!`

If there are errors, fix them and re-run. Do not commit fixes yet — if the fixes span multiple logically independent issues, split into per-issue commits; if it's a single consistent style fix, one commit is fine.

- [ ] **Step 2: Run ruff format check**

Run: `uv run ruff format --check .`
Expected: `N files already formatted` with no diffs.

If there are diffs, run `uv run ruff format .` and commit separately with message `Format with ruff`.

- [ ] **Step 3: Run mypy**

Run: `uv run mypy custom_components/elevenlabs_custom_tts`
Expected: `Success: no issues found in N source files`.

If there are errors, fix them inline. For spurious HA-api errors, check `pyproject.toml`'s `ignore_missing_imports` override.

- [ ] **Step 4: Run pytest**

Run: `uv run pytest -v`
Expected: all 21+ tests pass (9 const + 12+ resolver).

- [ ] **Step 5: Run pre-commit hooks end-to-end**

Run: `uv run pre-commit run --all-files`
Expected: all hooks pass (trailing-whitespace, end-of-file-fixer, check-json/yaml/toml, ruff check, ruff format).

If any hooks make changes, commit them with message `Pre-commit hygiene fixups`.

- [ ] **Step 6: Commit any pending fixups**

If steps 1-5 produced fixup commits, they should already be committed in-place. No extra action here.

---

## Task 14: Manual smoke test on a dev HA instance

**Files:** none (manual acceptance testing)

Automatable tests cannot cover the streaming path end-to-end without installing HA core (out of scope for this repo's CI strategy). This task documents the manual acceptance gate. It should be performed before pushing the branch and linked to in the PR description as the acceptance evidence.

- [ ] **Step 1: Install the branch on a development HA instance**

The typical flow is to symlink or copy `custom_components/elevenlabs_custom_tts/` into a HA config directory, restart HA, and confirm the integration loads without error in the HA log.

- [ ] **Step 2: Configure a voice profile with a multi-language-capable model**

Using the integration's options flow, create a profile (e.g. "Narrator EN") with:
- Model: `eleven_multilingual_v2`
- Any valid voice ID
- Language Override: Use pipeline language (default) — i.e., empty-string sentinel

- [ ] **Step 3: Trigger a multi-sentence Assist announcement**

Use Developer Tools → Services → `tts.speak` (or an Assist pipeline with a conversation agent) to generate a reply with at least 3 sentences. Example:

```yaml
service: tts.speak
target:
  entity_id: tts.elevenlabs_custom_tts
data:
  media_player_entity_id: media_player.your_player
  message: "Let me check the living room. The lights are on and set to fifty percent. The temperature is twenty-two degrees. Everything looks normal."
  language: en
  options:
    voice_profile: "Narrator EN"
```

- [ ] **Step 4: Verify the three acceptance criteria**

- [ ] Audio **starts playing** noticeably before the full message would finish synthesizing — i.e. time-to-first-audio is significantly lower than the one-shot baseline. A good sanity check: compare against a single `tts.speak` with the same message before the branch, if you have a recorded baseline. If not, it's enough that playback begins within ~1 second on a local network.
- [ ] Voice **tone, pace, and pitch stay consistent** across sentence seams. Listen for abrupt changes — there should be none, thanks to `previous_request_ids`.
- [ ] **No errors** in the HA log (`/config/home-assistant.log` or the UI log viewer). Warnings from `elevenlabs_custom_tts.tts` are OK if they're expected (e.g. unknown profile), but no stack traces.

- [ ] **Step 5: Repeat with profile language override to a non-pipeline language**

Re-run the same `tts.speak` with a profile whose Language Override is a specific code like `"sv"` (Swedish). Verify playback uses the Swedish pronunciation even though the pipeline language is English. This exercises the three-tier language resolution path end-to-end.

- [ ] **Step 6: Repeat with `LANGUAGE_AUTO`**

Re-run with a profile whose Language Override is `"auto"`. Verify playback succeeds (no `language_code` sent to ElevenLabs, auto-detection).

- [ ] **Step 7: Document the smoke test results in the PR description**

When opening the PR, include a checklist in the body with the ticked steps above and any notes / observed latencies.

---

## Task 15: Push branch and open PR

**Files:** none (git operations only)

- [ ] **Step 1: Push the branch**

Run: `git push -u origin feature/streaming-tts`
Expected: branch pushed, remote tracking set up.

- [ ] **Step 2: Open a pull request**

Run:

```bash
gh pr create --base main --head feature/streaming-tts --title "Streaming TTS via async_stream_tts_audio" --body "$(cat <<'EOF'
## Summary

Implements Home Assistant's optional `async_stream_tts_audio` on the ElevenLabs Custom TTS entity so audio starts playing as soon as the first sentence is synthesized (instead of waiting for the full MP3), and so LLM token streams can be pipelined into TTS for end-to-end latency wins.

- **New:** `async_stream_tts_audio` + `_process_tts_stream` on the entity
- **New:** `resolver.py` — pure helper module with shared profile / language / options resolution, unit-tested in pytest (12 tests) without HA core as a dev dependency
- **Refactor:** `async_get_tts_audio` delegates to `resolver.resolve` for a single source of truth
- **Approach:** port Home Assistant core's sentence-pipelined pattern (homeassistant/core#154663, October 2025), adapted to this integration's profile/options/language model. `previous_request_ids` preserves voice prosody across sentence seams.
- **Dependencies:** adds `sentence-stream==1.2.0` (same pin as HA core)
- **SDK pin:** unchanged — ships on the already-pinned `elevenlabs==2.3.0`

**Spec:** `docs/superpowers/specs/2026-04-11-streaming-tts-design.md`
**Plan:** `docs/superpowers/plans/2026-04-11-streaming-tts.md`

## Test plan

- [ ] `uv run ruff check .` passes
- [ ] `uv run ruff format --check .` passes
- [ ] `uv run mypy custom_components/elevenlabs_custom_tts` passes
- [ ] `uv run pytest -v` passes (21+ tests — 9 const + 12+ resolver)
- [ ] CI `lint-and-typecheck` workflow green
- [ ] CI `Validate` (HACS + Hassfest) workflow green

## Manual acceptance (smoke test)

- [ ] Multi-sentence Assist reply starts playing before synthesis completes
- [ ] Voice tone/pace/pitch consistent across sentence seams
- [ ] No errors in HA log
- [ ] Profile language override (e.g. `"sv"`) works when pipeline language is `"en"`
- [ ] `LANGUAGE_AUTO` profile override works (auto-detect, `language_code` omitted)
EOF
)"
```

Expected: PR URL returned.

- [ ] **Step 3: Watch CI**

Run: `gh pr checks --watch --interval 15`
Expected: all three checks pass.

- [ ] **Step 4: Done**

Do NOT merge without the user's explicit approval. This plan ends at "PR open, CI green." Human review and manual smoke test are gated on human judgement.
