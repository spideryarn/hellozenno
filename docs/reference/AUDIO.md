## Audio in HelloZenno

HelloZenno now stores multiple text-to-speech variants for both sentences and lemmas. Each variant keeps a short metadata payload describing how the audio was produced so that we can regenerate, audit, or experiment with different providers safely.

### See also
- `VOICE_ACCENTS.md` – how each voice earned its place in Greek, and how to check a new voice, model or language
- `../../backend/utils/audio_utils.py` – generation helpers (`ensure_sentence_audio_variants`, `ensure_lemma_audio_variants`)
- `../../backend/views/sentence_api.py` / `../../backend/views/lemma_api.py` – streaming & ensure endpoints
- `../../backend/docs/MODELS.md` – model reference for `SentenceAudio` and `LemmaAudio`
- `../../frontend/docs/FRONTEND_LEARN_FROM_SOURCEFILE.md` – Learn flow pre-generation notes
- `../../backend/docs/MIGRATIONS.md` – context for recent audio migrations

### Core principles
- **Auth**: streaming endpoints remain public; generation (`POST /audio/ensure`) requires authentication.
- **Variants-first**: both sentences and lemmas keep three cached variants (more if some are old, see below), in voices chosen at random from those for the language; deleting rows is safe as variants regenerate lazily.
- **Metadata over columns**: provider details (`voice_name`, `model`, tuning) live inside a JSON `metadata` field rather than dedicated columns.
- **Unified playback**: front-end components fetch the variant list, ensure the desired count exists, then play the stored URLs sequentially (shuffled each press).

---

## Data model

### `sentenceaudio`
- `sentence_id` (FK → `sentence`, cascade delete)
- `provider` (default `elevenlabs`)
- `audio_data` (MP3 blob)
- `metadata` (JSON, e.g. `{ "provider": "elevenlabs", "voice_name": "Sawyer", "voice_id": "8dEUmyPMdDdK91vboYih", "model": "eleven_multilingual_v2", "settings": {...} }`)
- `created_by` (nullable FK → `auth.users`)
- `created_at`, `updated_at`
- Indexes: `(sentence_id)`, `(sentence_id, created_at)`

### `lemmaaudio`
- Same shape as `sentenceaudio` but keyed by `lemma_id`
- Unique-per-voice enforcement happens in application logic by checking `metadata.voice_name`

### Legacy fields
- `Sentence.audio_data` is gone from the model, but the column and its old recordings are still in the database; all consumers should pivot to `SentenceAudio`.
- `LemmaAudio.voice_name` has been replaced by the `metadata` JSON payload.

---

## Generation helpers

Located in `backend/utils/audio_utils.py`:

```python
ensure_sentence_audio_variants(sentence, n=3)
ensure_lemma_audio_variants(lemma, n=3)
```

Both helpers:
- Inspect existing variants and build a set of distinct `voice_name`s from metadata.
- Choose additional voices from `speech_voices(language)` until the min(`n`, number of voices) target is met.
- Call `ensure_audio_data(...)` for each missing voice, and save each recording before generating the next, so a failure never wastes the ones already paid for.
- If ElevenLabs refuses a voice, e.g. because they retired it, log it and try another, up to two extra. Stop at any other failure. If there is at least one recording to play, the failure is logged and the call succeeds; if there are none, it raises.
- Return `(variants, created_count)` for convenience. They raise `AuthenticationRequiredForGenerationError` when new audio is needed and the Flask `g.user` is missing (scripts can disable the check via `enforce_auth=False`).

Sentences add SSML pauses (`should_add_delays=True`); lemmas keep delays off and pass a stable ElevenLabs setting (`{"stability": 0.92}`).

ElevenLabs gives no error for a language that a model doesn't support: it garbles it. So the languages in `ELEVENLABS_OTHER_LANGUAGES` use `ELEVENLABS_MODEL_FOR_OTHER_LANGUAGES`, without the pauses, as that model doesn't understand them. So does Greek: see `VOICE_ACCENTS.md`. When adding a language to the app, run the live check below.

### Which voices, and what happens to old recordings

Greek has its own voices, in `ELEVENLABS_VOICES_BY_LANGUAGE`. Every other language uses `ELEVENLABS_VOICE_POOL`.

When we change a language's voices or model, recordings made before the change stop being "current" (`is_current` in `audio_utils.py`). They are never deleted:

- They still play, but only to fill gaps: current ones are listed first, and random picks choose among those.
- They are replaced only when somebody listens: pressing a speaker button, opening a flashcard, or reaching a card in Learn. The page plays what there is, and asks for one better recording in the background, for next time (`replace_old=True`). Loading or preparing pages never replaces anything.
- Replacing stops for the day once `MAX_DAILY_RECORDINGS_WHEN_REPLACING` recordings of any kind have been made in the past 24 hours. Several requests at once can go slightly over. Filling a gap isn't limited.
- We estimate that 20 a day, at about 50 characters each, would be 30,000 characters a month. In December 2026 ElevenLabs charged us 0.4 credits a character, so about 12,000 of our roughly 33,000 monthly credits.

In languages that use `ELEVENLABS_MODEL`, every recording is current. Those made before December 2026 have no `voice_id`, and say their model is `elevenlabs-tts-v1`, which isn't a real name, so we can't tell exactly how they were made.

---

## API surface

| Method & Path | Description | Notes |
| --- | --- | --- |
| `GET /api/lang/sentence/{lang}/{id}/audio` | Streams a random sentence variant. Optional `?variant_id=123` pins a specific row. | Response headers: `X-Voice-Name`, `X-Voice-Variant-Id`, `X-Audio-Provider` |
| `GET /api/lang/sentence/{lang}/{id}/audio/variants` | Lists variants `[{ id, provider, metadata, current, created_at, url }]`, current ones first. | `url` already points to `?variant_id=` to simplify clients. |
| `POST /api/lang/sentence/{lang}/{slug}/audio/ensure?n=3` | Ensures up to N variants exist. | Returns `{ "created": int, "total": int, "variants": [...] }`; use these variants, as the cached list may be stale. Requires auth. |
| `GET /api/lang/lemma/{lang}/{lemma}/audio` | Same as sentence streaming (supports `?variant_id=`). | Headers mirror the sentence endpoint. |
| `GET /api/lang/lemma/{lang}/{lemma}/audio/variants` | Lists lemma variants with URLs. | Public, useful for admin/debug. |
| `POST /api/lang/lemma/{lang}/{lemma}/audio/ensure?n=3` | Ensures lemma variants exist. | Same as for sentences. |

Streaming endpoints cache-friendly: clients append `?variant_id=` for deterministic playback. Without the parameter, playback is random each request.

---

## Front-end behaviour

- Both the lemma and sentence audio buttons follow the same flow:
  1. Fetch `/audio/variants` to inspect the current variant count.
  2. If fewer than three are available, call `/audio/ensure?n=3` (shows a spinner); unauthenticated users hear any there are, or see a login prompt if there are none. If there are three but some aren't current, make the same call without waiting for it.
  3. Shuffle the first three URLs and play them sequentially, displaying a progress badge (`1/3 → 3/3`).
- Flashcards and Learn flow pre-generate variants server-side by invoking the ensure helpers during deck preparation, minimising latency while reviewing cards.
- Clients rely on the streaming headers to display the active voice (e.g., analytics, debug overlays) but do not expose per-voice controls in the UI.

---

## Operational notes

- **Regeneration**: deleting all rows from `sentenceaudio` or `lemmaaudio` is safe; variants will regenerate lazily via `ensure_*` helpers.
- **Logging**: back-end code logs ensure attempts with sentence/lemma IDs and the voice names chosen. Consider adding light metrics for per-voice usage.
- **Size limits**: `ensure_audio_data` enforces `MAX_AUDIO_SIZE_FOR_STORAGE`. For the ElevenLabs voices we use, single sentences remain well below the limit.
- **One-off scripts**: see `backend/oneoff/250120_generate_missing_audio_for_sentences.py` for a template that ensures variants in bulk (uses a Flask request context and `enforce_auth=False`).

---

## When it goes wrong

"New audio isn't available at the moment" means ElevenLabs couldn't make a recording. The API answers 502, and saved recordings still play. The reason is in the backend log: search for "ElevenLabs".

| Code in the log | What to do |
| --- | --- |
| `insufficient_credits` or `quota_exceeded` | Out of ElevenLabs credit |
| `voice_not_found`, or another about the voice | They retired several voices. A single one is only logged, as another is used instead. Replace them in `ELEVENLABS_VOICE_POOL` or `ELEVENLABS_VOICES_BY_LANGUAGE` in `backend/config.py` |
| `unauthorized` or `invalid_api_key` | Fix `ELEVENLABS_API_KEY` in `.env.prod` and redeploy |

"An internal error occurred" or "Failed to generate audio" means the fault is ours, e.g. the recording couldn't be saved.

### Checking against the real ElevenLabs

The test suite fakes ElevenLabs' server but uses its real SDK and tables built from the migrations. So it notices an SDK or database change, but not ElevenLabs retiring a voice or model, or a language that a model doesn't support. This does, for about 120 characters of credit:

```bash
ELEVENLABS_LIVE_API_KEY=... pytest backend/tests/backend/test_elevenlabs_live.py
```

`deploy.sh` makes similar recordings with production's key (`scripts/prod/check_paid_services.py`), and stops if any voice or model fails. Run the test above when you change the voices, and whenever audio stops working. ElevenLabs announces retirements in advance: [voices](https://elevenlabs.io/docs/help-center/product/voices/my-voices/what-are-default-voices), [models](https://elevenlabs.io/docs/overview/models#deprecated-models).

The `elevenlabs` version is pinned exactly in `backend/requirements.txt`, so that a deploy uses the one that was tested. Voices are used by ID, so they needn't be in the account's "My Voices", but that needs a paid ElevenLabs plan.

---

## Checklist when touching audio

- Update both `SentenceAudio` and `LemmaAudio` tables if schema changes are required.
- Keep the metadata payload shaped like `{ provider, voice_name, model, settings }` so downstream tooling can reason about audio provenance.
- When changing `ELEVENLABS_VOICE_POOL`, `ELEVENLABS_VOICES_BY_LANGUAGE`, `ELEVENLABS_MODEL` or the `elevenlabs` version, run the live check above.
- Remember to adapt the front-end constants in `frontend/src/lib/config.ts` (`LEMMA_AUDIO_SAMPLES`, `SENTENCE_AUDIO_SAMPLES`) if default counts change.






