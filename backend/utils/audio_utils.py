from typing import Optional, BinaryIO, Any
from pathlib import Path
import os
import random

import httpx
from elevenlabs.client import ElevenLabs
from elevenlabs.core.api_error import ApiError
from elevenlabs.types import VoiceSettings
from flask import g
from loguru import logger
from openai import OpenAI
from peewee import fn

from config import (
    DEFAULT_SPEECH,
    LEMMA_AUDIO_SAMPLES,
    MAX_AUDIO_SIZE_FOR_STORAGE,
    SENTENCE_AUDIO_SAMPLES,
    SPEECH_BY_LANGUAGE,
    SUPPORTED_LANGUAGES,
    Speech,
    TRANSCRIPTION_MODEL,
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
    Transcribe audio file using OpenAI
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

        response = client.audio.transcriptions.create(
            model=TRANSCRIPTION_MODEL,
            file=audio_file,
            languages=[target_language_code],
        )

        # "-" means "no text here", as in the image and HTML prompts
        text = response.text.strip() or "-"
        metadata = {"model": TRANSCRIPTION_MODEL}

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


def _elevenlabs_client() -> ElevenLabs:
    # Tests replace this with a client whose network is faked, so that they still go through
    # the real SDK
    return ElevenLabs(api_key=ELEVENLABS_API_KEY.get_secret_value().strip(), timeout=30)


def _speech_error(error: ApiError | httpx.HTTPError) -> SpeechGenerationError:
    """Why ElevenLabs refused, as one of its short codes if it gave one, e.g. "voice_not_found".

    See https://elevenlabs.io/docs/eleven-api/resources/errors
    """
    if not isinstance(error, ApiError):
        return SpeechGenerationError("no response")

    detail = error.body.get("detail") if isinstance(error.body, dict) else None
    detail = detail if isinstance(detail, dict) else {}
    # "status" is what they used before "code", but it can say more, e.g. "quota_exceeded" where
    # "code" is "unauthorized"
    codes = [str(detail.get("status") or ""), str(detail.get("code") or "")]
    # They don't say what a voice they have retired gives. The voice is part of the URL, so "not
    # found" may well mean the voice, whatever the code.
    # Never for login, credit or rate limits.
    about_the_voice = error.status_code not in (401, 402, 429) and (
        any("voice" in code for code in codes)
        or detail.get("param") == "voice_id"
        or error.status_code in (404, 410)
    )
    reason = codes[0] or codes[1] or f"status {error.status_code}"
    return SpeechGenerationError(reason, about_the_voice)


def speech_for(target_language_code: str) -> Speech:
    """The ElevenLabs model and voices for a language."""
    return SPEECH_BY_LANGUAGE.get(target_language_code, DEFAULT_SPEECH)


def ensure_audio_data(
    text: str,
    target_language_code: str,
    should_add_delays: bool = True,
    voice_name: Optional[str] = None,
    voice_settings: Optional[dict[str, Any]] = None,
) -> bytes:
    """Generate an MP3 of the text, in one of the language's voices.

    Raises SpeechGenerationError if ElevenLabs can't, or if what it sends can't be used.
    """
    model, voices = speech_for(target_language_code)
    voice_name = voice_name or next(iter(voices))
    options: dict[str, Any] = {}
    if voice_settings:
        options["voice_settings"] = VoiceSettings(**voice_settings)
    if model == "eleven_v4":
        # Unlike the default model, it can be told the language, but doesn't understand <break>
        options["language_code"] = target_language_code
        should_add_delays = False
    try:
        audio_data = b"".join(
            _elevenlabs_client().text_to_speech.convert(
                voices[voice_name],
                text=add_delays(text) if should_add_delays else text,
                model_id=model,
                output_format="mp3_44100_128",
                **options,
            )
        )
    except (ApiError, httpx.HTTPError) as e:
        error = _speech_error(e)
        logger.error(
            "ElevenLabs failed (voice={}, {}): {}", voice_name, error.reason, e
        )
        raise error from e

    # Storing an empty file would give a recording that can never play
    problem = None
    if not audio_data:
        problem = "empty recording"
    elif len(audio_data) > MAX_AUDIO_SIZE_FOR_STORAGE:
        problem = "recording too large"
    if problem:
        logger.error("ElevenLabs failed (voice={}): {}", voice_name, problem)
        raise SpeechGenerationError(problem)
    return audio_data


DEFAULT_AUDIO_PROVIDER = "elevenlabs"
# How many other voices to try when ElevenLabs refuses some
MAX_REFUSED_VOICES = 2


def select_random_voices(
    n: int, target_language_code: str, exclude: set[str] | None = None
) -> list[str]:
    """Select up to n distinct voices from the language's."""

    exclude = exclude or set()
    voices = speech_for(target_language_code).voices
    available = [voice for voice in voices if voice not in exclude]
    if not available or n <= 0:
        return []

    if n >= len(available):
        random.shuffle(available)
        return available

    return random.sample(available, n)


def _build_metadata(
    voice_name: str,
    target_language_code: str,
    settings: Optional[dict[str, Any]] = None,
) -> dict:
    model, voices = speech_for(target_language_code)
    return {
        "provider": DEFAULT_AUDIO_PROVIDER,
        "voice_name": voice_name,
        "voice_id": voices[voice_name],
        "model": model,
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
    so a failure never wastes recordings we have already paid for. If ElevenLabs refuses a voice,
    e.g. because they retired it, another is tried. If there is anything to play, a failure is
    logged rather than raised.

    Holds no database connection while waiting for ElevenLabs, as the pool is small.
    """
    audio_model = owner_field.model
    kind = owner_field.name
    language = str(owner.target_language_code)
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
    missing = min(n, len(speech_for(language).voices)) - len(voices)
    if missing <= 0:
        return variants, 0
    # With spares, in case ElevenLabs refuses some
    new_voices = select_random_voices(missing + MAX_REFUSED_VOICES, language, voices)

    if enforce_auth and getattr(g, "user", None) is None:
        raise AuthenticationRequiredForGenerationError(
            f"Authentication required to generate {kind} audio"
        )
    created_by = getattr(g, "user_id", None)

    done = created = refused = 0
    failure: Exception | None = None
    for voice_name in new_voices:
        if done == missing:
            break
        try:
            audio_data = ensure_audio_data(
                text=text,
                target_language_code=language,
                should_add_delays=should_add_delays,
                voice_name=voice_name,
                voice_settings=voice_settings,
            )
            with database.connection_context(), database.atomic():
                # Locked, and still with the text that we recorded
                owner_model = type(owner)
                unchanged = owner_model.select(owner_model.id).where(
                    owner_model.id == owner.id,
                    getattr(owner_model, kind) == getattr(owner, kind),
                )
                if not unchanged.for_update().exists():
                    raise UserInputError(
                        f"The {kind} was changed while it was being recorded. "
                        "Please reload the page and try again."
                    )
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
                    done += 1
                    continue
                audio_model.create(
                    **{kind: owner},
                    provider=DEFAULT_AUDIO_PROVIDER,
                    audio_data=audio_data,
                    metadata=_build_metadata(voice_name, language, voice_settings),
                    created_by=created_by,
                )
                done += 1
                created += 1
        except Exception as e:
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
            # After anything but a problem with this voice, e.g. no credit, another would most likely
            # fail too, and could cost time or money.
            refused += 1
            about_the_voice = getattr(e, "about_the_voice", False)
            if not about_the_voice or refused > MAX_REFUSED_VOICES:
                break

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
