from typing import Optional, BinaryIO, Any
from pathlib import Path
import os
import random
import re

import httpx
from elevenlabs.client import ElevenLabs
from elevenlabs.core.api_error import ApiError
from elevenlabs.types import VoiceSettings
from flask import g
from loguru import logger
from openai import OpenAI
from peewee import fn

from config import (
    ELEVENLABS_MODEL,
    ELEVENLABS_VOICE_POOL,
    LEMMA_AUDIO_SAMPLES,
    MAX_AUDIO_SIZE_FOR_STORAGE,
    SENTENCE_AUDIO_SAMPLES,
    SUPPORTED_LANGUAGES,
)
from db_models import Lemma, LemmaAudio, Sentence, SentenceAudio
from utils.env_config import ELEVENLABS_API_KEY, OPENAI_API_KEY
from utils.exceptions import (
    AuthenticationRequiredForGenerationError,
    SpeechGenerationError,
    UserInputError,
)

# Initialize OpenAI client
client = OpenAI(api_key=OPENAI_API_KEY.get_secret_value())


def validate_audio_file(file_path: Path) -> tuple[bool, Optional[str]]:
    """
    Validate an audio file for processing.
    Returns (is_valid, error_message).
    """
    if not file_path.exists():
        return False, "File does not exist"

    if file_path.suffix.lower() != ".mp3":
        return False, "Only MP3 files are supported"

    # Check file size
    file_size = os.path.getsize(file_path)
    if file_size == 0:
        return False, "File is empty"

    if file_size > MAX_AUDIO_SIZE_FOR_STORAGE:
        return (
            False,
            f"File too large (max {MAX_AUDIO_SIZE_FOR_STORAGE/(1024*1024):.1f}MB)",
        )

    return True, None


def transcribe_audio(
    file_obj: BinaryIO | Path, target_language_code: str
) -> tuple[str, dict]:
    """
    Transcribe audio file using OpenAI's Whisper
    Returns (transcribed_text, metadata).

    Args:
        file_obj: Either a Path to an audio file or a file-like object containing audio data
        target_language_code: ISO 639-1 code (e.g. 'el' for Greek)
    """
    if target_language_code not in SUPPORTED_LANGUAGES:
        raise ValueError(f"Language {target_language_code} not supported")

    try:
        # If it's a Path, open and read the file
        if isinstance(file_obj, Path):
            is_valid, error = validate_audio_file(file_obj)
            if not is_valid:
                raise ValueError(f"Invalid audio file: {error}")
            audio_file = open(file_obj, "rb")
        else:
            # For file-like objects, use directly
            audio_file = file_obj

        # Call Whisper API with improved parameters
        response = client.audio.transcriptions.create(
            model="whisper-1",
            file=audio_file,
            # Explicitly set the language for better accuracy
            language=target_language_code,
            # Request timestamps for potential future use
            timestamp_granularities=["segment"],
            # Add parameters to improve transcription quality
            temperature=0,
            # prompt="This is a song with lyrics in Greek",  # Help guide the model
        )

        # Extract text and metadata
        text = response.text
        metadata = {
            "model": "whisper-1",
            "duration": getattr(response, "duration", None),
            "language": getattr(response, "language", None),
            "segments": getattr(response, "segments", []),
        }

        return text, metadata

    finally:
        # Only close if we opened it
        if isinstance(file_obj, Path):
            audio_file.close()


def get_audio_file_info(file_path: Path) -> dict:
    """
    Get information about an audio file.
    Returns dict with size and other metadata.
    """
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    return {
        "size": os.path.getsize(file_path),
        "format": file_path.suffix.lower(),
    }


def add_delays(txt: str) -> str:
    """Add delay markers to text for speech synthesis."""
    delay_template = '<break time="%.2fs" />'

    # Process patterns in order: commas, periods, newlines
    txt_slow = txt
    # First handle commas
    if ", " in txt_slow:
        txt_slow = txt_slow.replace(", ", f", {delay_template % 0.5}")

    # Then handle periods, but not if they're part of a delay marker
    parts = txt_slow.split(". ")
    txt_slow = (f". {delay_template % 0.75}").join(parts)

    # Finally handle newlines
    parts = txt_slow.split("\n")
    txt_slow = (f"\n{delay_template % 1.0}").join(parts)

    return txt_slow


# ElevenLabs' errors carry a short code, e.g. "quota_exceeded" or "voice_not_found"
_SPEECH_ERROR_CODE = re.compile(r"[a-z_]{1,40}")


def _elevenlabs_client() -> ElevenLabs:
    # Tests replace this with a client whose network is faked, so that they still go through
    # the real SDK
    return ElevenLabs(api_key=ELEVENLABS_API_KEY.get_secret_value().strip(), timeout=30)


def _speech_error_code(error: Exception) -> str:
    """Why ElevenLabs refused, in a form that is safe to show: never its own message."""
    body = getattr(error, "body", None)
    detail = body.get("detail") if isinstance(body, dict) else None
    if isinstance(detail, dict):
        for code in (detail.get("status"), detail.get("code")):
            if isinstance(code, str) and _SPEECH_ERROR_CODE.fullmatch(code):
                return code
    status_code = getattr(error, "status_code", None)
    return f"status {status_code}" if status_code else "no response"


def ensure_audio_data(
    text: str,
    should_add_delays: bool = True,
    voice_name: Optional[str] = None,
    voice_settings: Optional[dict[str, Any]] = None,
) -> bytes:
    """Generate an MP3 of the text, in one of the voices in ELEVENLABS_VOICE_POOL.

    Raises SpeechGenerationError if ElevenLabs can't, or if what it sends can't be used.
    """
    voice_name = voice_name or next(iter(ELEVENLABS_VOICE_POOL))
    try:
        audio_data = b"".join(
            _elevenlabs_client().text_to_speech.convert(
                ELEVENLABS_VOICE_POOL[voice_name],
                text=add_delays(text) if should_add_delays else text,
                model_id=ELEVENLABS_MODEL,
                output_format="mp3_44100_128",
                **(
                    {"voice_settings": VoiceSettings(**voice_settings)}
                    if voice_settings
                    else {}
                ),
            )
        )
    except (ApiError, httpx.HTTPError) as e:
        code = _speech_error_code(e)
        logger.error("ElevenLabs failed (voice={}, {}): {}", voice_name, code, e)
        raise SpeechGenerationError(code) from e

    # Storing an empty file would give a recording that can never play
    if not audio_data:
        raise SpeechGenerationError("empty recording")
    if len(audio_data) > MAX_AUDIO_SIZE_FOR_STORAGE:
        raise SpeechGenerationError("recording too large")
    return audio_data


DEFAULT_AUDIO_PROVIDER = "elevenlabs"


def select_random_voices(n: int, exclude: set[str] | None = None) -> list[str]:
    """Select up to n distinct voices from the configured pool."""

    exclude = exclude or set()
    available = [voice for voice in ELEVENLABS_VOICE_POOL if voice not in exclude]
    if not available or n <= 0:
        return []

    if n >= len(available):
        random.shuffle(available)
        return available

    return random.sample(available, n)


def _is_duplicate_variant_error(exc: Exception) -> bool:
    """True only when an insert failed because the same voice already exists.

    Match the driver's SQLSTATE for unique_violation (23505), not peewee's
    IntegrityError: peewee maps foreign-key violations to IntegrityError too, so
    treating that class as "already there" would swallow a genuine failure to
    persist and report it to the caller as success.

    Note that neither audio table currently declares a uniqueness constraint on
    (entity, voice_name), so in practice this cannot fire and the check-then-insert
    above is the only guard against a concurrent duplicate. This stays as the
    correct classifier for when that constraint is added; until then a race
    inserts a duplicate row rather than raising.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if getattr(current, "pgcode", None) == "23505":
            return True
        # Peewee 3.18 re-raises inside a context manager, which puts the driver
        # error in __context__ rather than __cause__. Walk both.
        current = current.__cause__ or current.__context__
    return False


def _build_metadata(voice_name: str, settings: Optional[dict[str, Any]] = None) -> dict:
    return {
        "provider": DEFAULT_AUDIO_PROVIDER,
        "voice_name": voice_name,
        "voice_id": ELEVENLABS_VOICE_POOL[voice_name],
        "model": ELEVENLABS_MODEL,
        "settings": settings or {},
    }


def ensure_sentence_audio_variants(
    sentence: Sentence,
    n: int = SENTENCE_AUDIO_SAMPLES,
    *,
    enforce_auth: bool = True,
) -> tuple[list[SentenceAudio], int]:
    """Ensure up to n distinct voice variants exist for a sentence."""
    return _ensure_audio_variants(
        SentenceAudio.sentence,
        sentence,
        sentence.sentence,
        n,
        enforce_auth=enforce_auth,
        should_add_delays=True,
    )


def ensure_lemma_audio_variants(
    lemma: Lemma,
    n: int = LEMMA_AUDIO_SAMPLES,
    *,
    enforce_auth: bool = True,
) -> tuple[list[LemmaAudio], int]:
    """Ensure up to n distinct voice variants exist for a lemma."""
    return _ensure_audio_variants(
        LemmaAudio.lemma,
        lemma,
        lemma.lemma,
        n,
        enforce_auth=enforce_auth,
        should_add_delays=False,
        voice_settings={"stability": 0.92},
    )


def _ensure_audio_variants(
    owner_field,
    owner: Sentence | Lemma,
    text: str,
    n: int,
    *,
    enforce_auth: bool,
    should_add_delays: bool,
    voice_settings: Optional[dict[str, Any]] = None,
) -> tuple[list, int]:
    """Top up the recordings that `owner_field` links to `owner`, to n different voices.

    Returns all of them, and how many are new. Each one is saved before the next is generated,
    so a failure never wastes recordings we have already paid for. If there is anything to play,
    a failure is logged rather than raised.

    Holds no database connection while waiting for ElevenLabs, as the pool is small.
    """
    audio_model = owner_field.model
    kind = owner_field.name
    # Not `utils.db_connection.database`: that is None if this module is imported before init_db()
    database = audio_model._meta.database

    text = (text or "").strip()
    if not text:
        raise UserInputError("There is no text to make a recording of.")

    def load() -> list:
        with database.connection_context():
            return list(
                audio_model.select()
                .where(owner_field == owner)
                .order_by(audio_model.created_at)
            )

    variants = load()
    voices = {(v.metadata or {}).get("voice_name") for v in variants} - {None}
    missing = min(n, len(ELEVENLABS_VOICE_POOL)) - len(voices)
    new_voices = select_random_voices(missing, voices)
    if not new_voices:
        return variants, 0

    if enforce_auth and getattr(g, "user", None) is None:
        raise AuthenticationRequiredForGenerationError(
            f"Authentication required to generate {kind} audio"
        )
    created_by = getattr(g, "user_id", None)

    created = 0
    failure: Exception | None = None
    for voice_name in new_voices:
        try:
            audio_data = ensure_audio_data(
                text=text,
                should_add_delays=should_add_delays,
                voice_name=voice_name,
                voice_settings=voice_settings,
            )
            with database.connection_context():
                # A concurrent request may have saved this voice while we were generating it
                if (
                    audio_model.select()
                    .where(owner_field == owner)
                    .where(
                        fn.json_extract_path_text(audio_model.metadata, "voice_name")
                        == voice_name
                    )
                    .exists()
                ):
                    continue
                audio_model.create(
                    **{kind: owner},
                    provider=DEFAULT_AUDIO_PROVIDER,
                    audio_data=audio_data,
                    metadata=_build_metadata(voice_name, voice_settings),
                    created_by=created_by,
                )
                created += 1
        except Exception as e:
            if _is_duplicate_variant_error(e):
                continue
            # Pass the error as an argument, never in an f-string: with keyword arguments,
            # loguru treats braces in the message as placeholders and crashes
            logger.opt(exception=True).error(
                "Failed to make or save {} audio (id={}, voice={}): {}",
                kind,
                owner.id,
                voice_name,
                e,
            )
            failure = e
            break  # the next voice would most likely fail too, and may cost money

    # Read them again, as a concurrent request may have added some
    variants = load()
    if failure and not variants:
        raise failure
    return variants, created


def stream_random_sentence_audio(sentence_id: int) -> Optional[SentenceAudio]:
    """Fetch a random sentence audio variant."""

    return (
        SentenceAudio.select()
        .where(SentenceAudio.sentence == sentence_id)
        .order_by(fn.Random())
        .first()
    )
