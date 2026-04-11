# Streaming TTS for ElevenLabs Custom TTS

**Date:** 2026-04-11
**Status:** Design approved, pending implementation plan

## Problem

The integration's TTS entity currently implements only the mandatory one-shot
method: `async_get_tts_audio(message, language, options)` calls
`client.text_to_speech.convert(...)`, accumulates every byte of the async
generator into a buffer, and returns `("mp3", audio_bytes)` when the entire
utterance has been synthesized. The media player starts playing only after
the *last* chunk arrives, so time-to-first-audio is bounded below by the
full server-side generation time plus network cost.

This hurts two real use cases:

1. **Conversational Assist replies.** Even short replies wait for the full
   MP3 before a single sample is audible. For multi-sentence responses this
   adds noticeable latency to every interaction.
2. **LLM-streamed replies.** Home Assistant's conversation framework can
   stream LLM tokens to TTS via `async_stream_tts_audio`. Because we don't
   implement that method, HA falls back to one-shot once the LLM has
   finished — we throw away the chance to overlap TTS generation with LLM
   generation entirely.

The goal is to implement the optional `async_stream_tts_audio` method so HA
can feed us a message generator and receive an audio generator, minimising
time-to-first-audio and enabling LLM↔TTS pipelining while preserving the
voice profile, per-call options, and language-override behaviour already
supported by the one-shot path.

## Goals

- Implement `async_stream_tts_audio` alongside the existing
  `async_get_tts_audio`, using Home Assistant's `TTSAudioRequest` /
  `TTSAudioResponse` streaming contract.
- Minimise time-to-first-audio: start emitting audio bytes to HA as soon as
  the first sentence boundary in `request.message_gen` has been detected and
  ElevenLabs returns its first chunk.
- Preserve voice quality across sentence boundaries: voice tone and pacing
  must not drift visibly across the seams of a pipelined synthesis.
- Honour all the existing per-profile, per-call, and per-pipeline
  configuration the one-shot path respects (voice profile lookup, merged
  defaults, three-tier language resolution, `apply_text_normalization`,
  `LANGUAGE_AUTO` sentinel, etc.).
- Ship on the already-pinned `elevenlabs==2.3.0` SDK. No SDK version bump.

## Non-goals

- **WebSocket `stream-input` integration.** The SDK at 2.3.0 (and at
  latest 2.42.0) wraps this endpoint only in a synchronous client
  (`RealtimeTextToSpeechClient.convert_realtime`); there is no async
  counterpart. An HTTP-based sentence-pipelined approach with
  `previous_request_ids` for prosody continuity achieves comparable latency
  and quality without writing our own async WebSocket client or bridging
  sync code through an executor.
- **Changes to the one-shot error-handling contract.** The current
  `async_get_tts_audio` returns `None` on `ApiError`/`TimeoutError`/generic
  `Exception`. Refactoring that to raise `HomeAssistantError` is out of
  scope. The new streaming path will raise (it has no choice — async
  generators cannot return `None`) and this minor asymmetry is documented.
- **Per-profile streaming tunables** (sentence schedule, output format,
  latency optimisation knobs). Keep the schedule, format, and batching
  policy hard-coded to match Home Assistant core's production pattern. Any
  user-facing tunable is YAGNI until someone asks.
- **Integration tests against the real ElevenLabs API.** Would cost money
  per CI run and go flaky on every API hiccup. Rely on pure-function
  resolver tests plus a manual smoke test during PR review.

## Context: prior art in HA core

Home Assistant core added streaming to its built-in `elevenlabs` TTS
integration in October 2025 (core commit `f1e72c16`, PR
home-assistant/core#154663). Their implementation pins the same
`elevenlabs==2.3.0` we use, which validates that everything we need is
available on the current SDK.

Their pattern — which we port and adapt to our richer profile/options
model — is:

1. `async_stream_tts_audio` wraps the actual work in an async generator and
   returns it inside a `TTSAudioResponse`.
2. A background task consumes `request.message_gen`, feeds chunks into a
   `SentenceBoundaryDetector` (from the `sentence-stream` package), and
   appends completed sentences to a list, notifying the synth loop via an
   `asyncio.Event`.
3. The synth loop drains sentences according to a schedule: synthesise the
   first sentence immediately (lowest time-to-first-audio), up to the next
   3 while the first plays, then all remaining sentences together.
4. Each batch is synthesised via
   `client.text_to_speech.with_raw_response.stream(**kwargs)` as an async
   context manager — `stream.data` yields audio chunks, `stream.headers`
   exposes the `request-id`.
5. Each captured `request-id` is appended to a
   `deque[str](maxlen=MAX_REQUEST_IDS)` and passed to the *next* batch as
   `previous_request_ids=[...]`. ElevenLabs uses these as voice-prosody
   context, eliminating seams between sentences.
6. Models that don't support `previous_request_ids` (currently only
   `eleven_v3`, tracked in a `MODELS_PREVIOUS_INFO_NOT_SUPPORTED` tuple)
   skip the capture step and fall back to stateless per-batch streaming.

This port is the bulk of the implementation.

## Design

### Module layout

```
custom_components/elevenlabs_custom_tts/
├── __init__.py       (unchanged)
├── config_flow.py    (unchanged)
├── const.py          (new constants: MAX_REQUEST_IDS, MODELS_PREVIOUS_INFO_NOT_SUPPORTED)
├── manifest.json     (add sentence-stream dep, bump version)
├── resolver.py       (NEW — pure function, no HA imports)
└── tts.py            (refactor async_get_tts_audio to use resolver; add async_stream_tts_audio)
```

`resolver.py` is a new module with zero `homeassistant.*` imports so it
can be loaded by pytest using the same `pythonpath =
["custom_components/elevenlabs_custom_tts"]` trick already set up for
`test_const.py`.

### `resolver.py`

A single pure function plus a frozen dataclass. Imports only from
`.const` and `elevenlabs`.

```python
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Mapping

from elevenlabs import VoiceSettings

from .const import (
    ATTR_LANGUAGE,
    DEFAULT_APPLY_TEXT_NORMALIZATION,
    DEFAULT_MODEL,
    DEFAULT_SIMILARITY_BOOST,
    DEFAULT_SPEED,
    DEFAULT_STABILITY,
    DEFAULT_STYLE,
    DEFAULT_USE_SPEAKER_BOOST,
    LANGUAGE_AUTO,
    MODELS_PREVIOUS_INFO_NOT_SUPPORTED,
)


@dataclass(frozen=True)
class ResolvedTTSConfig:
    voice_id: str
    model_id: str
    voice_settings: VoiceSettings
    apply_text_normalization: str       # "on" | "off" | "auto"
    language_code: str | None           # None means "omit from API call"
    use_request_ids: bool               # False for models on the exclusion list
    profile_name: str | None            # for logging only


def resolve(
    options: Mapping[str, Any],
    voice_profiles: Mapping[str, Mapping[str, Any]],
    default_options: Mapping[str, Any],
    pipeline_language: str,
) -> ResolvedTTSConfig:
    """Collapse per-call options, profile, and pipeline language into one
    ResolvedTTSConfig. Both async_get_tts_audio and async_stream_tts_audio
    call this and consume the result."""
    ...
```

Behaviour mirrors the current inline logic in `async_get_tts_audio`:

1. **Profile lookup.** If `options["voice_profile"]` is set, look it up in
   `voice_profiles`. If not set, treat `options["voice"]` as a possible
   profile name and look that up too (the Assist pipeline passes the
   selected voice through as `voice`). Unknown profile names log a warning
   and fall through to `default_options` — never raise.
2. **Options merge.** `merged = {**default_options, **profile_data}` when
   a profile is in use; otherwise `merged = {**default_options, **options}`.
   This mirrors current behaviour: a profile's settings are authoritative
   and per-call `options` cannot override profile fields when a profile is
   active.

   Note that `language` is deliberately NOT read from `merged`. Both the
   per-call `options["language"]` and the profile `language` field are
   read directly from their sources by step 4 below — this is what makes
   the per-call language override work even when a profile is active,
   despite the rest of the merged dict excluding per-call fields.
3. **VoiceSettings construction** from `merged["stability"]`,
   `merged["similarity_boost"]`, `merged["style"]`,
   `merged["use_speaker_boost"]`, `merged["speed"]`.
4. **Language resolution (three-tier).** Priority: per-call
   `options["language"]` → profile `language` field (read directly, not
   from `merged`) → `pipeline_language`. At any level, `LANGUAGE_AUTO`
   (`"auto"`) collapses to `language_code=None` (which the caller uses to
   omit `language_code` from the API call so ElevenLabs auto-detects from
   the text). Empty string at the profile level means "no override" and
   falls through to the next tier — it does NOT become `None`.
5. **`use_request_ids`.** `merged["model_id"] not in
   MODELS_PREVIOUS_INFO_NOT_SUPPORTED`.

### `const.py` additions

```python
# Home Assistant core homeassistant/components/elevenlabs/const.py has the
# same two constants. Kept in lockstep with HA core's streaming TTS pattern.
MAX_REQUEST_IDS = 3

# Models that do NOT accept `previous_request_ids` on the streaming
# endpoint. Currently only `eleven_v3`. Used by the streaming path to skip
# request-id capture/replay gracefully for these models — they still stream,
# just without prosody continuity across sentence batches.
MODELS_PREVIOUS_INFO_NOT_SUPPORTED: tuple[str, ...] = ("eleven_v3",)
```

### `tts.py` — refactor of `async_get_tts_audio`

Replace the inline resolution logic with a call to `resolver.resolve`.
Everything else stays: wrap `client.text_to_speech.convert(...)` in the
existing `async_timeout.timeout(30)` window, accumulate the async
generator into `bytes`, return `("mp3", audio_bytes)`, keep the
`TimeoutError`/`ApiError`/generic `Exception` handlers that log and
return `None`.

```python
async def async_get_tts_audio(
    self, message: str, language: str, options: dict[str, Any] | None = None
) -> TtsAudioType:
    options = options or {}
    voice_profiles = self._config_entry.options.get("voice_profiles", {})
    resolved = resolver.resolve(
        options, voice_profiles, self.default_options, language
    )

    convert_params: dict[str, Any] = {
        "text": message,
        "voice_id": resolved.voice_id,
        "model_id": resolved.model_id,
        "voice_settings": resolved.voice_settings,
        "apply_text_normalization": resolved.apply_text_normalization,
    }
    if resolved.language_code is not None:
        convert_params["language_code"] = resolved.language_code

    try:
        with async_timeout.timeout(30):
            audio_generator = self._client.text_to_speech.convert(**convert_params)
            audio_bytes = b""
            async for chunk in audio_generator:
                audio_bytes += chunk
            if not audio_bytes:
                _LOGGER.error("No audio data received from ElevenLabs")
                return None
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
```

### `tts.py` — new `async_stream_tts_audio`

```python
async def async_stream_tts_audio(
    self, request: TTSAudioRequest
) -> TTSAudioResponse:
    """Generate streamed speech from an incoming text generator."""
    voice_profiles = self._config_entry.options.get("voice_profiles", {})
    resolved = resolver.resolve(
        request.options, voice_profiles, self.default_options, request.language
    )
    return TTSAudioResponse("mp3", self._process_tts_stream(request, resolved))
```

The generator itself — faithful port of HA core's `_process_tts_stream`,
adapted to use our `ResolvedTTSConfig`:

```python
async def _process_tts_stream(
    self, request: TTSAudioRequest, resolved: ResolvedTTSConfig
) -> AsyncGenerator[bytes]:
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

                try:
                    async with self._client.text_to_speech.with_raw_response.stream(
                        **kwargs
                    ) as stream:
                        async for chunk_bytes in stream.data:
                            yield chunk_bytes
                        if resolved.use_request_ids:
                            if rid := stream.headers.get("request-id"):
                                previous_request_ids.append(rid)
                            else:
                                previous_request_ids.clear()
                except ApiError as exc:
                    _LOGGER.warning(
                        "ElevenLabs streaming TTS failed: %s", exc, exc_info=True
                    )
                    raise HomeAssistantError(
                        f"ElevenLabs streaming TTS failed: {exc}"
                    ) from exc
    finally:
        accumulator_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await accumulator_task
```

### Data flow — worked example

A four-sentence LLM reply:

```
t=0ms     │ HA starts streaming LLM tokens into message_gen
          ▶ synth loop awaits sentences_ready (blocked)

t=180ms   │ accumulator detects boundary, appends s1, sets event
          ▶ synth loop wakes; schedule=[1,3]→[3]; batch=[s1]
          ▶ open stream #1 (no previous_request_ids)
          ▶ yield first audio chunk (~t=400ms)                         ← HA plays audio

t=450ms   │ accumulator appends s2, s3 (event already set)

t=900ms   ▶ stream #1 drained; capture rid1 → previous_request_ids=[rid1]
          ▶ loop back; new_sentences=[s2,s3]; take=3; batch=[s2,s3]
          ▶ open stream #2 with previous_request_ids=[rid1]
          ▶ yield audio chunks for s2+s3                               ← continuous

t=1200ms  │ message_gen exhausted → sentences_complete=True
          ▶ stream #2 drained; capture rid2 → previous_request_ids=[rid1, rid2]

t=1400ms  ▶ loop back; new_sentences=[s4]; schedule empty; take=1
          ▶ open stream #3 with previous_request_ids=[rid1, rid2]
          ▶ yield audio chunks for s4                                  ← continuous

t=1800ms  ▶ stream #3 drained; sentences empty; sentences_complete → break
          ▶ enter finally block; cancel accumulator (already done); generator exits
```

Key properties this gives us:

- **Time-to-first-audio** ≈ time-to-first-sentence-boundary + one HTTP
  round-trip + ElevenLabs' initial generation latency. No dependence on
  total message length.
- **Continuous playback** across sentence batches so long as
  `audio_duration(batch_N) > synth_time(batch_N+1)`. The `[1, 3]`
  schedule is tuned so the first sentence's playback buys enough time to
  synthesise the next three in flight.
- **Prosody continuity** via `previous_request_ids` — up to three prior
  generations are replayed as voice context on every subsequent batch, so
  tone and pacing stay consistent across seams.
- **Zero output-side buffering**. Audio bytes flow straight from
  `stream.data` to HA's `data_gen` consumer.

### Error handling

Six failure modes:

1. **Resolver failure** (e.g. unknown profile name).
   `resolver.resolve` is total — it logs a warning for unknown profiles
   and falls back to `default_options`. No exception raised; streaming
   starts normally.

2. **`ApiError` on first `with_raw_response.stream(...)`.**
   Cancelled by the `try/except ApiError` around the stream context
   manager. The `finally` block cancels the accumulator task. Raise
   `HomeAssistantError` with the ElevenLabs error as the cause.

3. **`ApiError` mid-stream (Nth sentence, N ≥ 2).**
   Same handling as #2. User has already heard sentences 1..N−1; they
   play out whatever HA has already buffered downstream. No rollback.

4. **HTTP timeout or generic network failure during streaming.**
   No explicit `async_timeout.timeout(...)` around the streaming loop —
   long LLM replies legitimately take long. Rely on the httpx client's
   per-request timeout configured on the shared `AsyncElevenLabs`
   client. The stream loop's only explicit catch is `ApiError`, matching
   HA core: anything the SDK wraps as `ApiError` is handled cleanly
   (cancel accumulator, raise `HomeAssistantError`), anything else
   (raw `httpx.TimeoutException`, `ConnectionError`, `asyncio.CancelledError`
   from upstream, etc.) propagates out of the async generator. HA's TTS
   framework logs such errors from the data_gen consumer, the outer
   `try/finally` still cancels the accumulator, and the media player sees
   the stream terminate. This intentionally matches HA core's exception
   coverage — not broader.

5. **`request.message_gen` raises** (LLM provider error, user cancels at
   the conversation agent level).
   Exception propagates through the `_add_sentences` coroutine's
   `finally` block (which still sets `sentences_complete = True` and the
   event) and out of the background task. The synth loop sees
   `sentences_complete`, drains whatever sentences it already has, and
   exits cleanly via the `break` path — user hears the partial message.
   The outer `try/finally` then awaits the accumulator task to retrieve
   the stored exception, catches it, logs a WARNING with `exc_info=True`,
   and terminates the generator normally. We deliberately do NOT re-raise
   into HA's `data_gen` consumer: the exception happened in a sibling
   background task that the consumer never owned, and re-raising after
   partial audio has already been yielded would be misleading. This is
   strictly better than HA core's behaviour, which lets the task exception
   become an asyncio "Task exception was never retrieved" warning from
   the default exception handler instead of a structured integration log.

6. **`GeneratorExit`** (HA consumer stops iterating early).
   The `try/finally` around the synth loop cancels `accumulator_task`
   deterministically on any exit path — `break`, `raise`, or
   `GeneratorExit`. This is an improvement over HA core, which only
   cancels the accumulator inside the `ApiError` handler; a clean
   completion or early consumer cancellation leaks the background task
   until `message_gen` naturally exhausts.

### Departures from HA core

| | HA core | This integration |
|---|---|---|
| **Entity owns resolution logic?** | yes, inlined in both methods | no, delegated to `resolver.resolve` |
| **Profile model** | no profiles; single `voice_settings` on the entity | full profile lookup with 3-tier language resolution and per-profile `apply_text_normalization` + `speed` |
| **`ApiError` inside stream loop** | cancel accumulator, raise | same |
| **`message_gen` exception** | propagate out of bg task (default asyncio handler logs) | caught + logged as WARNING via the outer `try/finally`, stream ends cleanly |
| **`GeneratorExit` cleanup** | no explicit cancellation | `try/finally` cancels accumulator |
| **Sentence schedule** | `[1, 3]` then batch | `[1, 3]` then batch |
| **`output_format`** | `mp3_44100_128` | `mp3_44100_128` |
| **`MAX_REQUEST_IDS`** | 3 | 3 |
| **`MODELS_PREVIOUS_INFO_NOT_SUPPORTED`** | `("eleven_v3",)` | `("eleven_v3",)` |

### Testing strategy

**`tests/test_resolver.py`** — pure-function unit tests, zero HA
imports, zero network, <10 ms per test. Uses the existing pytest
`pythonpath` trick to import `resolver` directly without loading
`__init__.py`.

Cases (approximately 14):

- Profile lookup via explicit `options["voice_profile"]`
- Profile lookup via `options["voice"]` matching a profile key (the Assist
  pipeline code path)
- `options["voice"]` that doesn't match any profile → falls through to
  defaults
- Unknown profile name → warning logged, falls back to defaults, no
  exception raised
- Profile overrides of `stability` / `similarity_boost` / `style` /
  `speed` / `use_speaker_boost` all reflected in `VoiceSettings`
- `apply_text_normalization` default and profile-overridden values
- Language: per-call set, profile set, pipeline set → per-call wins
- Language: profile set, pipeline set, no per-call → profile wins
- Language: only pipeline set → pipeline wins
- Language: per-call = `LANGUAGE_AUTO` → `language_code is None`
- Language: profile = `LANGUAGE_AUTO`, no per-call → `language_code is None`
- Language: profile = empty string (the "no override" sentinel) → falls
  through to pipeline, NOT `None`
- `use_request_ids = True` for a profile on `eleven_multilingual_v2`
- `use_request_ids = False` for a synthetic profile on `eleven_v3`
  (defensive — the dropdown never offers this model, but the resolver
  must handle it)

**Not tested in pytest:** the streaming loop
(`_process_tts_stream`) itself. The value/complexity ratio of mocking
`AsyncElevenLabs.text_to_speech.with_raw_response.stream(...)` is poor:
the mock ends up larger than the function under test, and it validates
only that our code correctly talks to the mock — not the real SDK, not
the real HA `TTSAudioRequest`/`TTSAudioResponse` types, not the real
`SentenceBoundaryDetector`, none of the things that actually break.

**What covers the streaming loop instead:**

- The resolver tests cover every decision the streaming loop makes
  *before* contacting ElevenLabs.
- The loop body is a faithful port of proven HA-core code.
- Hassfest (existing CI) validates the entity's interface shape against
  the HA TTS API at PR time.
- **Manual smoke test during PR review:** install the branch on a dev
  HA instance, point Assist at a voice profile, trigger a multi-sentence
  announcement, confirm (a) audio starts playing before the full message
  is synthesised, (b) voice tone is consistent across sentence seams,
  (c) no errors in the HA log. Documented as an acceptance step in the
  PR description.

**Dependencies and CI:**

- Add `sentence-stream==1.2.0` to both `manifest.json` `requirements` and
  `pyproject.toml` `[project] dependencies`. Same pin as HA core.
- `uv sync` in CI pulls it automatically for the test environment.
- No CI workflow changes needed.

### Manifest version

Bump `custom_components/elevenlabs_custom_tts/manifest.json` `version`
from `0.7.0` to `0.8.0`. Minor bump reflects a user-visible feature
addition (streaming playback) with no breaking changes to existing
profile storage or options.

## Risks and open questions

- **`sentence-stream` as a new dependency.** Version `1.2.0` is pinned
  by HA core and has been running in production since October 2025, but
  its transitive deps should be verified as trivially installable in our
  uv environment on first CI run. Risk is low.
- **`SentenceBoundaryDetector` behaviour on non-Latin scripts.** HA
  core's pattern assumes sentence boundaries exist in the text. For
  languages without western punctuation, the detector may emit fewer
  boundaries and degrade the streaming benefit to "stream the whole
  message in one batch". Acceptable — worst case is we match the
  one-shot latency, which is what we do today.
- **`previous_request_ids` across voice-id changes.** If a future
  profile or per-call override swaps voice mid-utterance (not currently
  possible — resolution happens once per call), the captured request
  IDs would point at a different voice. The current design resolves
  once per `async_stream_tts_audio` call, so this is not reachable.
- **HA core drift.** If HA core changes its streaming TTS pattern (new
  schedule, different output format, deprecated `with_raw_response`,
  etc.), we'll drift. This is acceptable — HA core's implementation is
  a reference for the first version, not a contract, and we'll review
  on SDK bumps.

## Implementation order (for the plan step)

The writing-plans skill will turn this into a task list, but roughly:

1. Add `sentence-stream` to `manifest.json` and `pyproject.toml`. Verify
   `uv sync` resolves.
2. Add `MAX_REQUEST_IDS` and `MODELS_PREVIOUS_INFO_NOT_SUPPORTED` to
   `const.py`.
3. Create `resolver.py` with `ResolvedTTSConfig` and `resolve()`. Port
   the existing inline resolution logic from `tts.py` into it.
4. Write `tests/test_resolver.py` covering every case above. Run.
5. Refactor `async_get_tts_audio` to call `resolver.resolve` and consume
   the returned `ResolvedTTSConfig`. Verify manifest-validation CI still
   passes.
6. Add `async_stream_tts_audio` + `_process_tts_stream` to the entity.
7. Bump manifest `version` to `0.8.0`.
8. Self-smoke on a dev HA instance. Document the acceptance test in the
   PR body.
