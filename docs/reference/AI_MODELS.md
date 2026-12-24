# AI models

Every AI model Hello Zenno uses, where each is set, and how to compare and upgrade them.
Providers retire models, and a retired model fails without any change on our side.

See also:
- `docs/reference/AUDIO.md` - how speech works, its voices, and a live check of ElevenLabs
- `backend/docs/DEVOPS.md` - deploying, and how a change to gjdutils reaches production
- `docs/reference/CONFIGURATION.md` - other settings

## The models

The version is in the setting, not here. So are the end dates: look them up on the provider's page.

| Job | Provider | Set in | If it breaks | End dates |
| --- | --- | --- | --- | --- |
| All text: dictionary entries, translation, finding words and phrases, reading text from images and web pages, generated texts, Learn sentences | Anthropic | `CLAUDE_MODEL_NAME` in `backend/config.py` | No new texts processed, no new dictionary entries, no new Learn sentences. Saved ones still show | [Anthropic](https://platform.claude.com/docs/en/about-claude/model-deprecations) |
| Turning an uploaded recording into text | OpenAI | `TRANSCRIPTION_MODEL` in `backend/config.py` | Uploaded recordings are saved, but processing them into text fails | [OpenAI](https://developers.openai.com/api/docs/deprecations) |
| Speaking words and sentences | ElevenLabs | Two models in `backend/config.py`: `DEFAULT_SPEECH` for most languages, and `SPEECH_BY_LANGUAGE` for Greek and 11 others | No new recordings. Saved ones still play | [ElevenLabs models](https://elevenlabs.io/docs/overview/models#deprecated-models) |
| The voices it speaks in, which retire separately | ElevenLabs | `ELEVENLABS_VOICE_POOL` and `GREEK_VOICES` in `backend/config.py` | The same, for that voice | [ElevenLabs voices](https://elevenlabs.io/docs/help-center/product/voices/my-voices/what-are-default-voices) |
| Developers only: the reviewers in "triple review" | Factory | `model:` in each `.factory/droids/*.md`, repeated in `docs/generic/CHIEF_ENGINEER.md` | That reviewer doesn't run. Readers notice nothing | [Factory](https://docs.factory.ai/cli/user-guides/choosing-your-model) |
| Developers only: reviews and tasks through the Codex CLI | OpenAI | `DEFAULT_MODEL` in `scripts/run-codex.ts`, and the examples in `AGENTS.md` | The review doesn't run. Readers notice nothing | [OpenAI](https://developers.openai.com/api/docs/deprecations) |

All the app's Claude calls go through `generate_gpt_from_template` in `backend/utils/vocab_llm_utils.py`, which
fills in the model. Pass `model=` to use another for one call.

To see which Claude models our key can call (free):

```bash
source .env.local
curl -s https://api.anthropic.com/v1/models \
  -H "x-api-key: $CLAUDE_API_KEY" -H "anthropic-version: 2023-06-01" \
  | python -c "import json,sys; [print(m['id']) for m in json.load(sys.stdin)['data']]"
```

## Upgrading a model

1. Read the provider's migration notes, e.g. [Anthropic's](https://platform.claude.com/docs/en/about-claude/models/migration-guide).
   Look for parameters it now rejects.
2. Compare the old and new models, as below, and read the outputs.
3. Change the setting. Check that the SDK version in `backend/requirements.txt` supports the model,
   and that you tested with that version.
4. Run the backend tests. They fake every provider unless you ask for
   the live ones, so a pass doesn't show that the model works.
5. Get a review, merge and deploy (`backend/docs/DEVOPS.md`).
6. On the live site, logged in, use what that model does. `/sys/health-check` doesn't call any of them.
   - Claude: open a word that has no entry yet, and process a short new text.
   - Transcription: upload a short recording, process it, and read the text. The upload alone proves nothing.
   - Speech: play a word that has no recording yet.

If the provider changes too, update the privacy and terms pages, which name the main ones.

## Comparing models

**Claude.** `scripts/compare_models.py` runs every prompt template on made-up inputs with two models:

```bash
python scripts/compare_models.py OLD_MODEL NEW_MODEL            # only prints the expected cost
source .env.local && export CLAUDE_API_KEY
python scripts/compare_models.py OLD_MODEL NEW_MODEL --spend    # makes the calls
```

One run is 22 calls, and costs about $0.25 for two Sonnets. `--runs 3` shows how much answers vary by
themselves. A new prompt template needs an input in `scripts/compare_models_inputs/inputs.json`, and
a test fails until it has one.

It reports failures, bad JSON, answers cut short, stray Markdown, a typed `\n`, time and cost. It
saves the outputs under `logs/`. Read them, because it can't notice missing content (dropped
paragraphs, fewer example sentences) or a poor translation.

**Transcription.** Not in the script. For gpt-transcribe we had macOS `say` read made-up text in Greek,
Spanish, German and Thai, transcribed it with both models, and counted the wrong words. We also tried
silence, a long recording and every language code we support. It cost about $0.40. Don't loop a short
clip to make a long one: the repeats confuse the result. Computer voices are easier than real people,
so listen to a real recording too.

**Speech.** Two models are in use: the default, and another for Greek and 11 languages that the default
doesn't support. We have checked foreign accents only in Greek, and found no consistent difference
between the two: see `docs/reference/VOICE_ACCENTS.md`. To compare models, generate the same few
sentences with each and listen, in more than one language. `docs/reference/AUDIO.md`, "Checking against the real ElevenLabs", has a
quick check that the current model and voices still work.

## What past upgrades taught us

- **Between deploys, nothing here notices a retired model.** Sonnet 4 was retired in June 2026, and
  everything that used Claude was broken in production for about ten weeks. The tests fake Claude, the
  health check doesn't call it, and the warning email was missed. `deploy.sh` now runs
  `scripts/prod/check_paid_services.py`, which calls all three providers and stops a
  full production deploy if one fails, unless it is told to skip the check.
- **Newer models take prompts more literally.** Told to `Use "\n\n" to separate paragraphs`, Sonnet 5.6
  typed a backslash and an n. Read the text, not just whether the JSON parses.
- **Voices retire too.** Every voice we used was an ElevenLabs default voice, and that whole
  set ends on one day, 31 December 2026. Most of the ones we use now have no end date. Seven of
  the Greek ones come with two years' notice instead: see `GREEK_VOICES` in `backend/config.py`.
- **Test with the SDK version production installs.** anthropic 1.x removed `temperature`, so passing it
  failed in production while an older local version worked. That is why `requirements.txt` limits the
  versions.

## Claude details

The first four are handled in gjdutils (`call_claude_gpt` in `llms_claude.py`), not in this repo.

- `temperature`, `top_p` and `top_k` are rejected from Sonnet 5 and Opus 4.7 onwards.
- The first block of a reply is often `thinking`, not the answer. Take the first whose `type` is `text`.
- Thinking counts towards `max_tokens`, so leave room.
- A refusal arrives as HTTP 200 with `stop_reason: "refusal"`.
- The default effort differs between models: `medium` on Sonnet 5.6, `high` on Sonnet 5. gjdutils
  can't set it. On our prompts medium did as well as high, and was faster.
- A name like `claude-sonnet-5-6` always means the same model. There is no "latest" name.
