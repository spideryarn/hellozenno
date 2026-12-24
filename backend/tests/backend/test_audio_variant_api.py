"""Tests for the audio-variant plumbing shared by the lemma and sentence APIs.

From the button's request, through ElevenLabs and the database, to the bytes that are played.
"""

from types import SimpleNamespace
from unittest.mock import patch
from datetime import datetime

import psycopg2
import pytest
from flask import g
from loguru import logger
from peewee import __exception_wrapper__

from config import ELEVENLABS_MODEL, ELEVENLABS_VOICE_POOL
from db_models import Lemma, LemmaAudio, Sentence, SentenceAudio
from tests.mocks.audio_mocks import FAKE_MP3
from utils import audio_utils
from utils.audio_utils import _is_duplicate_variant_error
from utils.flashcard_utils import get_flashcard_sentence_data
from views.lemma_api import _serialise_lemma_audio_variants
from views.sentence_api import _serialise_sentence_audio_variants


class _PgError(psycopg2.IntegrityError):
    """A psycopg2 error carrying a SQLSTATE, whose pgcode is read-only."""

    def __init__(self, message: str, pgcode: str):
        super().__init__(message)
        self._pgcode = pgcode

    @property
    def pgcode(self) -> str:
        return self._pgcode


def _wrapped_pg_error(pgcode: str, message: str = "driver error") -> Exception:
    """Raise a driver error through peewee's real wrapper and return the result.

    Deliberately not hand-built: peewee 3.18 re-raises inside a context manager,
    so the driver error lands in __context__ rather than __cause__. A fabricated
    chain hid that, and the classifier read only __cause__ - the test passed
    while production could not recognise a real uniqueness violation.
    """
    try:
        with __exception_wrapper__:
            raise _PgError(message, pgcode)
    except Exception as exc:
        return exc
    raise AssertionError("expected the wrapper to re-raise")


def _fake_variant(variant_id: int = 7):
    return SimpleNamespace(
        id=variant_id,
        provider="elevenlabs",
        metadata={"voice_name": "Alice"},
        created_at=datetime(2026, 1, 2, 3, 4, 5),
    )


class TestIsDuplicateVariantError:
    """Only a real uniqueness collision may be swallowed as 'already there'."""

    def test_wrapped_unique_violation_is_a_duplicate(self):
        assert _is_duplicate_variant_error(_wrapped_pg_error("23505"))

    def test_unique_violation_on_the_exception_itself_is_a_duplicate(self):
        assert _is_duplicate_variant_error(_PgError("duplicate key", "23505"))

    def test_foreign_key_violation_is_not_a_duplicate(self):
        # 23503 is foreign_key_violation - a created_by pointing at a missing
        # user. Peewee maps this to IntegrityError just like a unique violation,
        # so classifying by exception type is what turned a genuine persistence
        # failure into a 200 with an empty variants list.
        assert not _is_duplicate_variant_error(_wrapped_pg_error("23503"))

    def test_not_null_violation_is_not_a_duplicate(self):
        assert not _is_duplicate_variant_error(_wrapped_pg_error("23502"))

    def test_arbitrary_error_is_not_a_duplicate(self):
        assert not _is_duplicate_variant_error(RuntimeError("connection lost"))


class TestSerialiseVariants:
    def test_lemma_variant_url_targets_the_specific_variant(self):
        [out] = _serialise_lemma_audio_variants("el", "καλός", [_fake_variant()])
        assert out["id"] == 7
        assert out["provider"] == "elevenlabs"
        assert out["metadata"] == {"voice_name": "Alice"}
        # The lemma must be percent-encoded, and the id pinned, so playback
        # doesn't re-randomise the voice on every fetch.
        assert out["url"] == (
            "/api/lang/lemma/el/%CE%BA%CE%B1%CE%BB%CF%8C%CF%82/audio?variant_id=7"
        )

    def test_sentence_variant_url_targets_the_specific_variant(self):
        [out] = _serialise_sentence_audio_variants("el", 42, [_fake_variant()])
        assert out["url"] == "/api/lang/sentence/el/42/audio?variant_id=7"

    def test_missing_metadata_becomes_an_empty_dict(self):
        variant = _fake_variant()
        variant.metadata = None
        [out] = _serialise_lemma_audio_variants("el", "x", [variant])
        assert out["metadata"] == {}


VARIANT_MODELS = {"lemma": LemmaAudio, "sentence": SentenceAudio}


@pytest.fixture(params=["lemma", "sentence"])
def owner(request, client):
    """A lemma or sentence with no recordings, and the URL that makes some."""
    if request.param == "lemma":
        model = Lemma.create(
            lemma="δοκιμή",
            target_language_code="el",
            translations=["test"],
            part_of_speech="noun",
            is_complete=True,
        )
        path = model.lemma
    else:
        model = Sentence.create(
            sentence="Αυτή είναι μια δοκιμή",
            translation="This is a test",
            target_language_code="el",
        )
        path = model.slug
    return SimpleNamespace(
        kind=request.param,
        model=model,
        audio=VARIANT_MODELS[request.param],
        ensure_url=f"/api/lang/{request.param}/el/{path}/audio/ensure",
    )


def _voices(variants) -> set[str]:
    return {variant["metadata"]["voice_name"] for variant in variants}


class TestEnsureAudio:
    """The tables here are built from the migrations, and only ElevenLabs' server is fake."""

    def test_recordings_are_generated_saved_and_played(self, client, owner, elevenlabs):
        response = client.post(f"{owner.ensure_url}?n=3")

        assert response.status_code == 200, response.get_json()
        body = response.get_json()
        assert (body["created"], body["total"]) == (3, 3)
        # The client plays straight from this list rather than re-reading the
        # publicly-cached listing endpoint, so it must actually be present.
        assert len(_voices(body["variants"])) == 3
        for variant in body["variants"]:
            played = client.get(variant["url"])
            assert (played.status_code, played.mimetype) == (200, "audio/mpeg")
            assert played.data == FAKE_MP3
            # Safari won't play audio from a server that ignores Range
            part = client.get(variant["url"], headers={"Range": "bytes=0-1"})
            assert (part.status_code, part.data) == (206, FAKE_MP3[:2])

        assert {r["model_id"] for r in elevenlabs.requests} == {ELEVENLABS_MODEL}
        assert {r["voice_id"] for r in elevenlabs.requests} == {
            variant["metadata"]["voice_id"] for variant in body["variants"]
        }

        # Pressing the button again costs nothing
        assert client.post(f"{owner.ensure_url}?n=3").get_json()["created"] == 0
        assert len(elevenlabs.requests) == 3

    def test_recordings_made_before_a_failure_are_kept_and_playable(
        self, client, owner, elevenlabs
    ):
        elevenlabs.credit = 1

        response = client.post(f"{owner.ensure_url}?n=3")

        assert response.status_code == 200, response.get_json()
        assert response.get_json()["created"] == 1
        assert owner.audio.select().count() == 1
        assert len(elevenlabs.requests) == 2, "stops at the first failure"

        # Once it works again, only the missing ones are made
        elevenlabs.credit = None
        assert client.post(f"{owner.ensure_url}?n=3").get_json()["created"] == 2
        assert owner.audio.select().count() == 3

    def test_the_reader_is_told_why_elevenlabs_refused(self, client, owner, elevenlabs):
        elevenlabs.credit = 0

        response = client.post(owner.ensure_url)

        assert response.status_code == 502
        body = response.get_json()
        assert body["message"] == (
            "The speech service couldn't make this recording (quota_exceeded)."
        )
        assert "private" not in str(body)

    def test_a_retired_voice_is_named_as_the_problem(self, client, owner, monkeypatch):
        monkeypatch.setitem(ELEVENLABS_VOICE_POOL, "Alicia", "retired")
        monkeypatch.setattr(
            audio_utils, "select_random_voices", lambda n, exclude: ["Alicia"]
        )
        response = client.post(owner.ensure_url)
        assert response.status_code == 502
        assert "voice_not_found" in response.get_json()["message"]

    def test_an_empty_recording_is_not_saved(self, client, owner, elevenlabs):
        elevenlabs.audio = b""
        assert client.post(owner.ensure_url).status_code == 502
        assert owner.audio.select().count() == 0

    def test_failure_to_save_is_a_500_and_the_real_error_is_logged(
        self, client, owner, elevenlabs
    ):
        # Not a duplicate: that's 23505. Braces, as they used to crash the logging.
        boom = _wrapped_pg_error("23503", "row {id} is missing")
        logged = []
        handler = logger.add(logged.append, level="ERROR")
        try:
            with patch.object(owner.audio, "create", side_effect=boom):
                response = client.post(f"{owner.ensure_url}?n=3")
        finally:
            logger.remove(handler)

        assert response.status_code == 500
        assert "created" not in response.get_json()
        assert "row {id}" not in str(response.get_json())
        assert "row {id} is missing" in logged[0]
        assert "Failed to make or save" in logged[0]
        assert len(elevenlabs.requests) == 1, "stops paying once it can't save"

    def test_a_duplicate_insert_is_tolerated(self, client, owner):
        dupe = _wrapped_pg_error("23505")  # another request won the race

        with patch.object(owner.audio, "create", side_effect=dupe):
            response = client.post(f"{owner.ensure_url}?n=1")

        assert response.status_code == 200
        assert response.get_json()["created"] == 0


@pytest.fixture
def sentence(client):
    return Sentence.create(
        sentence="Αυτή είναι μια δοκιμή",
        translation="This is a test",
        target_language_code="el",
    )


class TestLearnAudio:
    def test_a_card_gets_one_recording_and_reuses_it(self, client, sentence):
        url = f"/api/lang/learn/sentence/{sentence.id}/ensure-audio"
        first, second = client.post(url), client.post(url)

        assert first.status_code == second.status_code == 200
        assert first.get_json()["generated"] is True
        assert second.get_json()["generated"] is False
        assert first.get_json()["audio_data_url"] == second.get_json()["audio_data_url"]
        assert client.get(first.get_json()["audio_data_url"]).data == FAKE_MP3

    def test_a_failure_says_why(self, client, sentence, elevenlabs):
        elevenlabs.credit = 0
        response = client.post(f"/api/lang/learn/sentence/{sentence.id}/ensure-audio")
        assert response.status_code == 502
        assert "quota_exceeded" in response.get_json()["message"]


def test_logged_out_visitor_can_play_a_flashcard_with_only_one_recording(
    client, sentence
):
    with client.application.test_request_context():
        g.user = None
        assert get_flashcard_sentence_data("el", sentence.slug)["audio_requires_login"]

    client.post(f"/api/lang/sentence/el/{sentence.slug}/audio/ensure?n=1")

    with client.application.test_request_context():
        g.user = None
        data = get_flashcard_sentence_data("el", sentence.slug)
        assert data["audio_url"]
        assert not data["audio_requires_login"]
