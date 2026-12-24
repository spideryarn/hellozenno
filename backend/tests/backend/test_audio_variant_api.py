"""Tests for the audio-variant plumbing shared by the lemma and sentence APIs.

From the button's request, through ElevenLabs and the database, to the bytes that are played.
"""

from types import SimpleNamespace
from unittest.mock import patch
from datetime import datetime

import httpx
import pytest
from flask import g
from loguru import logger
from peewee import IntegrityError

from config import ELEVENLABS_MODEL_FOR_OTHER_LANGUAGES, ELEVENLABS_VOICES_BY_LANGUAGE
from db_models import Lemma, LemmaAudio, Sentence, SentenceAudio
from tests.fixtures_for_tests import create_test_sourcefile
from tests.mocks.audio_mocks import FAKE_MP3
from utils import audio_utils
from utils.flashcard_utils import get_flashcard_sentence_data
from views.lemma_api import _serialise_lemma_audio_variants
from views.sentence_api import _serialise_sentence_audio_variants

GREEK_VOICES = ELEVENLABS_VOICES_BY_LANGUAGE["el"]


def _fake_variant(variant_id: int = 7):
    return SimpleNamespace(
        id=variant_id,
        provider="elevenlabs",
        metadata={"voice_name": "Alice"},
        created_at=datetime(2026, 1, 2, 3, 4, 5),
    )


def test_a_recording_is_current_only_with_the_right_voice_and_model():
    good = {"voice_id": GREEK_VOICES["Nikos"], "model": "eleven_v4"}
    assert audio_utils.is_current(good, "el")
    assert not audio_utils.is_current({**good, "voice_id": "retired"}, "el")
    assert not audio_utils.is_current({"model": "eleven_v4"}, "el")
    assert not audio_utils.is_current({**good, "model": "eleven_multilingual_v2"}, "el")
    assert not audio_utils.is_current(None, "el")
    # Nikos is only for Greek
    assert not audio_utils.is_current(good, "vi")
    assert audio_utils.is_current(None, "es")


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


NO_NEW_AUDIO = "New audio isn't available at the moment."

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


def _add_old_recordings(owner) -> None:
    """As migration 045 left them, as saved before we stored voice ids, and in a voice we still use
    but with the old model."""
    for metadata in (
        {"voice_name": "Brian"},
        {"voice_name": "Sarah", "model": "elevenlabs-tts-v1", "settings": {}},
        {
            "voice_name": "Alicia",
            "voice_id": GREEK_VOICES["Alicia"],
            "model": "eleven_multilingual_v2",
        },
    ):
        owner.audio.create(
            **{owner.kind: owner.model},
            provider="elevenlabs",
            audio_data=b"old",
            metadata=metadata,
            created_at=datetime(2025, 9, 1),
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

        assert {r["model_id"] for r in elevenlabs.requests} == {
            ELEVENLABS_MODEL_FOR_OTHER_LANGUAGES
        }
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
        assert len(elevenlabs.requests) == 2, "another voice wouldn't help"

        # Once it works again, only the missing ones are made
        elevenlabs.credit = None
        assert client.post(f"{owner.ensure_url}?n=3").get_json()["created"] == 2
        assert owner.audio.select().count() == 3

    def test_out_of_credit_is_plain_to_the_reader_and_explained_in_the_log(
        self, client, owner, elevenlabs
    ):
        elevenlabs.credit = 0
        logged = []
        handler = logger.add(logged.append, level="ERROR")
        try:
            response = client.post(f"{owner.ensure_url}?n=3")
        finally:
            logger.remove(handler)

        assert response.status_code == 502
        assert response.get_json()["message"] == NO_NEW_AUDIO
        assert "quota_exceeded" not in str(response.get_json())
        assert "quota_exceeded" in logged[0]
        assert len(elevenlabs.requests) == 1, "another voice wouldn't help"

    def test_a_retired_voice_is_replaced_by_another(
        self, client, owner, elevenlabs, monkeypatch
    ):
        voices = list(GREEK_VOICES)[:6]
        for name in voices[:2]:
            elevenlabs.voices.remove(GREEK_VOICES[name])
        monkeypatch.setattr(
            audio_utils, "select_random_voices", lambda n, language, exclude: voices[:n]
        )
        logged = []
        handler = logger.add(logged.append, level="ERROR")
        try:
            response = client.post(f"{owner.ensure_url}?n=3")
        finally:
            logger.remove(handler)

        assert response.status_code == 200, response.get_json()
        assert _voices(response.get_json()["variants"]) == set(voices[2:5])
        assert len(elevenlabs.requests) == 5, "makes no more than were asked for"
        assert voices[0] in logged[0] and "voice_not_found" in logged[0]

    def test_gives_up_if_every_voice_is_refused(self, client, owner, elevenlabs):
        elevenlabs.voices.clear()
        response = client.post(f"{owner.ensure_url}?n=3")
        assert response.status_code == 502
        assert response.get_json()["message"] == NO_NEW_AUDIO
        assert len(elevenlabs.requests) == 3

    def test_old_recordings_are_replaced_one_at_a_time_and_kept(
        self, client, owner, elevenlabs
    ):
        _add_old_recordings(owner)
        for good in (1, 2, 3):
            body = client.post(f"{owner.ensure_url}?n=3").get_json()
            assert (body["created"], body["total"]) == (1, 3 + good)
            # The button plays the first three
            current = [variant["current"] for variant in body["variants"]]
            assert current == [True] * good + [False] * 3
            # Without a variant_id, it is a random one, but never an old one
            url = body["variants"][0]["url"].partition("?")[0]
            assert {client.get(url).data for _ in range(8)} == {FAKE_MP3}

        assert client.post(f"{owner.ensure_url}?n=3").get_json()["created"] == 0
        assert len(elevenlabs.requests) == 3

    def test_gaps_are_filled_before_old_recordings_are_replaced(
        self, client, owner, elevenlabs, monkeypatch
    ):
        # Filling a gap isn't limited
        monkeypatch.setattr(audio_utils, "MAX_DAILY_RECORDINGS_WHEN_REPLACING", 0)
        _add_old_recordings(owner)
        owner.audio.delete().where(
            owner.audio.id == owner.audio.select().first().id
        ).execute()
        body = client.post(f"{owner.ensure_url}?n=3").get_json()
        assert [v["current"] for v in body["variants"]] == [True, False, False]

    def test_gaps_are_filled_with_voices_it_does_not_have(
        self, client, owner, monkeypatch
    ):
        _add_old_recordings(owner)
        owner.audio.delete().where(
            owner.audio.id == owner.audio.select().first().id
        ).execute()
        # Sarah and Alicia are left, both old. We still use Alicia, so she must not be picked again
        voices = {name: GREEK_VOICES[name] for name in ("Nikos", "Anna", "Alicia")}
        monkeypatch.setattr(audio_utils, "speech_voices", lambda language: voices)
        monkeypatch.setattr(audio_utils.random, "sample", lambda names, n: names[-n:])
        monkeypatch.setattr(audio_utils, "MAX_REFUSED_VOICES", 0)
        body = client.post(f"{owner.ensure_url}?n=3").get_json()
        assert len(_voices(body["variants"])) == len(body["variants"]) == 3

    def test_old_recordings_still_play_if_they_cannot_be_replaced(
        self, client, owner, elevenlabs, monkeypatch
    ):
        _add_old_recordings(owner)
        elevenlabs.credit = 0
        response = client.post(f"{owner.ensure_url}?n=3")
        assert (response.status_code, response.get_json()["created"]) == (200, 0)
        assert client.get(response.get_json()["variants"][0]["url"]).data == b"old"
        assert len(elevenlabs.requests) == 1

        elevenlabs.credit = None
        monkeypatch.setattr(audio_utils, "MAX_DAILY_RECORDINGS_WHEN_REPLACING", 1)
        assert client.post(f"{owner.ensure_url}?n=3").get_json()["created"] == 1
        assert client.post(f"{owner.ensure_url}?n=3").get_json()["created"] == 0

    def test_asking_for_many_does_not_get_round_the_limit(
        self, client, owner, elevenlabs, monkeypatch
    ):
        monkeypatch.setattr(audio_utils, "MAX_DAILY_RECORDINGS_WHEN_REPLACING", 0)
        _add_old_recordings(owner)
        assert client.post(f"{owner.ensure_url}?n=23").get_json()["created"] == 0
        assert elevenlabs.requests == []

    def test_every_recording_counts_in_a_language_that_uses_the_usual_model(
        self, client, owner, elevenlabs
    ):
        _add_old_recordings(owner)
        owner.model.target_language_code = "es"
        owner.model.save()
        body = client.post(owner.ensure_url.replace("/el/", "/es/")).get_json()
        assert (body["created"], body["total"]) == (0, 3)
        assert all(variant["current"] for variant in body["variants"])
        assert elevenlabs.requests == [], "pays for nothing new"

    def test_an_empty_recording_is_not_saved(self, client, owner, elevenlabs):
        elevenlabs.audio = b""
        assert client.post(owner.ensure_url).status_code == 502
        assert owner.audio.select().count() == 0
        assert len(elevenlabs.requests) == 1

    def test_no_answer_is_not_retried(self, client, owner, elevenlabs, monkeypatch):
        def time_out(request):
            elevenlabs.requests.append({})
            raise httpx.ReadTimeout("too slow")

        monkeypatch.setattr(elevenlabs, "_respond", time_out)
        response = client.post(owner.ensure_url)
        assert response.status_code == 502
        assert response.get_json()["message"] == NO_NEW_AUDIO
        assert len(elevenlabs.requests) == 1

    def test_failure_to_save_is_a_500_and_the_real_error_is_logged(
        self, client, owner, elevenlabs
    ):
        # Braces, as they used to crash the logging
        boom = IntegrityError("row {id} is missing")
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

    def test_a_card_with_an_old_recording_gets_a_better_one(self, client, sentence):
        _add_old_recordings(
            SimpleNamespace(audio=SentenceAudio, kind="sentence", model=sentence)
        )
        sourcefile = create_test_sourcefile(Sentence._meta.database)
        sentence.provenance = "learn"
        sentence.sourcefile = sourcefile
        sentence.save()
        generate = (
            f"/api/lang/learn/sourcefile/el/{sourcefile.sourcedir.slug}/{sourcefile.slug}"
            "/generate"
        )

        def card():
            body = {"lemmas": [], "num_sentences": 1, "skip_audio": True}
            [card] = client.post(generate, json=body).get_json()["sentences"]
            return card

        before = card()
        assert client.get(before["audio_data_url"]).data == b"old"
        # The page can play it at once, and asks for another
        assert (before["audio_status"], before["audio_current"]) == ("ready", False)

        response = client.post(f"/api/lang/learn/sentence/{sentence.id}/ensure-audio")
        assert response.get_json()["generated"] is True
        after = card()
        assert after["audio_data_url"] == response.get_json()["audio_data_url"]
        assert client.get(after["audio_data_url"]).data == FAKE_MP3
        assert (after["audio_status"], after["audio_current"]) == ("ready", True)

    def test_a_failure_says_why(self, client, sentence, elevenlabs):
        elevenlabs.credit = 0
        response = client.post(f"/api/lang/learn/sentence/{sentence.id}/ensure-audio")
        assert response.status_code == 502
        assert response.get_json()["message"] == NO_NEW_AUDIO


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
        assert "variant_id=" in data["audio_url"]
        assert not data["audio_requires_login"]


def test_a_flashcard_plays_an_old_recording_only_if_there_is_no_better_one(
    client, sentence, elevenlabs
):
    _add_old_recordings(
        SimpleNamespace(audio=SentenceAudio, kind="sentence", model=sentence)
    )

    def played() -> set[tuple[bytes, bool]]:
        with client.application.test_request_context():
            g.user = {"id": "test"}
            cards = [get_flashcard_sentence_data("el", sentence.slug) for _ in range(8)]
        return {
            (client.get(card["audio_url"]).data, card["audio_current"])
            for card in cards
        }

    assert played() == {(b"old", False)}
    assert elevenlabs.requests == [], "opening the page mustn't wait for ElevenLabs"
    # What the page then does in the background
    client.post(f"/api/lang/sentence/el/{sentence.slug}/audio/ensure?n=1")
    assert played() == {(FAKE_MP3, True)}
    assert SentenceAudio.select().where(SentenceAudio.sentence == sentence).count() == 4


def test_a_flashcard_without_audio_says_why(client, sentence, elevenlabs):
    elevenlabs.credit = 0
    with client.application.test_request_context():
        g.user = {"id": "test"}
        data = get_flashcard_sentence_data("el", sentence.slug)

    assert data["audio_url"] is None
    assert not data["audio_requires_login"]
    assert data["audio_error"] == NO_NEW_AUDIO
