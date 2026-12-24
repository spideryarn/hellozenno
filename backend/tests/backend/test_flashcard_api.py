"""The flashcard pages, through the API that the site uses."""

import pytest
from flask import g

from db_models import (
    Lemma,
    Profile,
    Sentence,
    SentenceLemma,
    Sourcedir,
    Sourcefile,
    SourcefileWordform,
    UserLemma,
    Wordform,
)
from tests.fixtures_for_tests import create_test_sentence

API = "/api/lang/el/flashcards"
USER_ID = "00000000-0000-0000-0000-000000000000"  # conftest.py creates this one


def _file(filename: str, sourcedir: Sourcedir) -> Sourcefile:
    return Sourcefile.create(
        filename=filename,
        sourcedir=sourcedir,
        sourcefile_type="text",
        text_target="",
        text_english="",
        metadata={},
    )


def _word(text: str, sourcedir: Sourcedir) -> tuple[Lemma, Sentence]:
    """A word, found in a new file in this folder, and a sentence that uses it."""
    lemma = Lemma.create(lemma=text, target_language_code="el", translations=["?"])
    wordform = Wordform.create(
        wordform=text, target_language_code="el", lemma_entry=lemma
    )
    file = _file(f"{text}.txt", sourcedir)
    SourcefileWordform.create(sourcefile=file, wordform=wordform)
    sentence = Sentence.create(
        sentence=f"Να {text}", translation="?", target_language_code="el"
    )
    SentenceLemma.create(sentence=sentence, lemma=lemma)
    return lemma, sentence


@pytest.fixture
def folder(client):
    return Sourcedir.create(path="Animals", target_language_code="el")


def test_practising_a_folder(client, folder, monkeypatch):
    profile = Profile.create(user_id=USER_ID)

    def log_in():
        g.user, g.user_id, g.profile = {"id": profile.user_id}, profile.user_id, profile
        return True

    monkeypatch.setattr("utils.auth_utils._attempt_authentication_and_set_g", log_in)
    cat, cat_sentence = _word("γάτα", folder)
    _word("ψωμί", Sourcedir.create(path="Food", target_language_code="el"))
    in_folder = f"?sourcedir={folder.slug}"

    landing = client.get(f"{API}/landing{in_folder}").get_json()
    assert (landing["lemma_count"], landing["sourcedir"]["name"]) == (1, "Animals")

    # Whichever sentence is picked first, last or in between, it's from this folder
    for pick in (min, max):
        monkeypatch.setattr("utils.sentence_utils.random.randint", pick)
        card = client.get(f"{API}/random{in_folder}").get_json()
        assert card["slug"] == cat_sentence.slug

    card = client.get(f"{API}/sentence/{card['slug']}{in_folder}").get_json()
    assert (card["text"], card["lemma_count"]) == ("Να γάτα", 1)
    assert [word["word"] for word in card["recognized_words"]] == ["γάτα"]
    assert client.get(card["audio_url"]).status_code == 200

    # A word that the reader has chosen to ignore doesn't come up
    UserLemma.ignore_lemma(profile.user_id, cat)
    response = client.get(f"{API}/random{in_folder}")
    assert response.status_code == 404
    assert response.get_json()["error_code"] == "no_sentences_match_required_lemmas"


@pytest.mark.parametrize("kind", ["sourcedir", "sourcefile"])
def test_nothing_has_been_processed_yet(client, folder, kind):
    # Not because there are no sentences at all
    _word("ψωμί", Sourcedir.create(path="Food", target_language_code="el"))
    file = _file("new.txt", folder)
    query = f"?{kind}={(folder if kind == 'sourcedir' else file).slug}"

    response = client.get(f"{API}/random{query}")
    assert response.status_code == 404
    # The page chooses its message by this
    assert response.get_json()["error_code"] == f"{kind}_has_no_vocabulary"

    landing = client.get(f"{API}/landing{query}")
    assert (landing.status_code, landing.get_json()["lemma_count"]) == (200, 0)


def test_what_does_not_exist_is_a_404_that_says_so(client):
    def error(path):
        response = client.get(f"/api/lang/{path}")
        assert response.status_code == 404
        return response.get_json()["error"]

    assert "No sentences" in error("el/flashcards/random")
    sentence = Sentence.create(
        sentence="Να", translation="?", target_language_code="el"
    )
    assert "Sentence not found" in error(f"fr/flashcards/sentence/{sentence.slug}")
    assert "Sourcedir not found" in error("el/flashcards/random?sourcedir=missing")
    assert "Sourcefile not found" in error("el/flashcards/landing?sourcefile=missing")


def test_flashcard_sentence_recognizes_accented_wordforms(
    fixture_for_testing_db, client
):
    """Accented Greek wordforms must still be recognised in flashcard sentences.

    `get_flashcard_sentence_data` used to load every wordform for the language and
    filter in Python. It now prefilters in SQL, which is where this can silently
    break: `extract_tokens` strips accents, so the stored (accented) wordforms only
    match if the SQL fold mirrors `normalize_text`. A regression here would show up
    as empty tooltips rather than an error, so assert on real accented content.
    """
    from utils.flashcard_utils import get_flashcard_sentence_data

    sentence = create_test_sentence(fixture_for_testing_db)

    # create_test_sentence already makes the "σπίτι" lemma, so reuse it.
    lemma, _ = Lemma.get_or_create(
        lemma="σπίτι",
        target_language_code="el",
        defaults={"part_of_speech": "noun", "translations": ["house"]},
    )
    for wordform_text in ("σπίτι", "μεγάλο"):
        Wordform.create(
            wordform=wordform_text,
            target_language_code="el",
            lemma_entry=lemma,
            translations=["house"],
        )
    # Present in the language but absent from the sentence: must not be returned.
    Wordform.create(
        wordform="θάλασσα",
        target_language_code="el",
        lemma_entry=lemma,
        translations=["sea"],
    )

    with client.application.test_request_context():
        data = get_flashcard_sentence_data(
            target_language_code="el", slug=sentence.slug
        )

    assert "error" not in data
    recognised = {w["word"] for w in data["recognized_words"]}
    assert "σπίτι" in recognised
    assert "μεγάλο" in recognised
    assert "θάλασσα" not in recognised
