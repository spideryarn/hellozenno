#!/usr/bin/env python3
"""Checks that the AI services we pay for work, with production's keys and the models we use.

    python scripts/prod/check_paid_services.py

Makes a one-word recording in each of our voices, which between them use both ElevenLabs models, and
names any voice that has gone. Then has OpenAI transcribe the first of them, and asks Claude one short
question. Uses the keys in .env.prod, and no database.

It makes each request once, with no retries. If ElevenLabs refuses for a reason that isn't about the
voice, it isn't asked again. deploy.sh runs this before it changes anything.
"""

import io
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

# Override, because env_config would prefer any keys already set in this shell
load_dotenv(ROOT / ".env.prod", override=True)
os.environ["USE_LOCAL_TO_PROD"] = "1"
# These would send production's keys to another server
for name in ("OPENAI_BASE_URL", "ANTHROPIC_BASE_URL"):
    os.environ.pop(name, None)

from functools import partial

from loguru import logger

from config import (
    CLAUDE_MODEL_NAME,
    ELEVENLABS_VOICE_POOL,
    GREEK_VOICES,
)
from utils import audio_utils
from utils.exceptions import SpeechGenerationError
from utils.vocab_llm_utils import anthropic_client

# Last, because it needs utils to have loaded the keys
from gjdutils.llms_claude import call_claude_gpt

logger.remove()  # we print each failure ourselves

WORD = "γεια"
# (voice, language, word): every voice once. Greek and Spanish use different models
RECORDINGS = [(voice, "el", WORD) for voice in GREEK_VOICES]
RECORDINGS += [
    (voice, "es", "hola")
    for voice in ELEVENLABS_VOICE_POOL
    if voice not in GREEK_VOICES
]
ONCE = {"max_retries": 0, "timeout": 60}

make_elevenlabs_client = audio_utils._elevenlabs_client


def elevenlabs_client_without_retries():
    client = make_elevenlabs_client()
    speech = client.text_to_speech
    speech.convert = partial(speech.convert, request_options={"max_retries": 0})
    return client


audio_utils._elevenlabs_client = elevenlabs_client_without_retries
audio_utils.client = audio_utils.client.with_options(**ONCE)

failed = []


def fail(provider, problem):
    print(f"FAILED  {provider}: {problem}")
    if provider not in failed:
        failed.append(provider)


def check_voices():
    """Return the first recording, with its language and word, or None."""
    first = None
    for number, (voice, language, word) in enumerate(RECORDINGS, 1):
        name = f"{voice} ({language}, {audio_utils.speech_for(language).model})"
        try:
            audio = audio_utils.ensure_audio_data(
                word, language, voice_name=voice, voice_settings={"stability": 0.92}
            )
        except SpeechGenerationError as error:
            fail("ElevenLabs", f"{name}: {error.reason}")
            if not error.about_the_voice:
                left = len(RECORDINGS) - number
                print(f"        Not a problem with the voice, so {left} not tried")
                break
            continue
        if audio[:3] == b"ID3" or audio[:1] == b"\xff":
            print(f"ok      ElevenLabs: {name}, {len(audio)} bytes")
            first = first or (audio, language, word)
        else:
            fail("ElevenLabs", f"{name}: what it sent is not an MP3")
    return first


def check_transcription(first):
    if not first:
        print("SKIPPED OpenAI: ElevenLabs made no recording for it to transcribe")
        return
    recording, language, word = first
    file = io.BytesIO(recording)
    file.name = "check.mp3"
    try:
        text, _ = audio_utils.transcribe_audio(file, language)
        if text == "-":  # transcribe_audio's way to say it heard nothing
            fail("OpenAI", f"heard nothing, though we said '{word}'")
        else:
            print(f"ok      OpenAI: heard '{text}' (we said '{word}')")
    except Exception as error:
        fail("OpenAI", f"{type(error).__name__}: {error}")


def check_claude():
    try:
        answer, _ = call_claude_gpt(
            "Translate the Greek word 'καλός' into English. Reply with one word.",
            client=anthropic_client.with_options(**ONCE),
            model=CLAUDE_MODEL_NAME,
            max_tokens=1000,
        )
        if answer.strip():
            print(f"ok      Claude: 'καλός' means '{answer.strip()}'")
        else:
            fail("Claude", "its answer was empty")
    except Exception as error:
        fail("Claude", f"{type(error).__name__}: {error}")


# Prices in December 2026: ElevenLabs $6 for 30,000 credits, at one per character; gpt-transcribe
# $0.0045 a minute; Claude Sonnet 5.6 $2 and $10 per million tokens in and out, and at most 1000 out
credits = sum(len(word) for _, _, word in RECORDINGS)
cost = credits * 6 / 30_000 + 0.001
print(
    f"This makes at most {len(RECORDINGS) + 2} requests:\n"
    f"  ElevenLabs: {len(RECORDINGS)}, using about {credits} credits\n"
    f"  OpenAI ({audio_utils.TRANSCRIPTION_MODEL}): 1, of about a second of audio\n"
    f"  Claude ({CLAUDE_MODEL_NAME}): 1, of a few words\n"
    f"Expected cost: ${cost:.3f}, nearly all of it from the monthly ElevenLabs credit\n"
)
check_transcription(check_voices())
check_claude()

print(f"\nFAILED: {', '.join(failed)}" if failed else "\nAll the paid services work")
sys.exit(1 if failed else 0)
