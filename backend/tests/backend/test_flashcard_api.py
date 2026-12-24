"""The flashcard pages, through the API that the site uses."""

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

API = "/api/lang/el/flashcards"
USER_ID = "00000000-0000-0000-0000-000000000000"  # conftest.py creates this one


def _word(text: str, sourcedir: Sourcedir) -> tuple[Lemma, Sentence]:
    """A word found in a file of its own in this folder, and a sentence that uses it."""
    lemma = Lemma.create(lemma=text, target_language_code="el", translations=["?"])
    wordform = Wordform.create(
        wordform=text, target_language_code="el", lemma_entry=lemma
    )
    file = Sourcefile.create(
        filename=f"{text}.txt",
        sourcedir=sourcedir,
        sourcefile_type="text",
        text_target=text,
        text_english="",
        metadata={},
    )
    SourcefileWordform.create(sourcefile=file, wordform=wordform)
    sentence = Sentence.create(
        sentence=f"Να {text}", translation="?", target_language_code="el"
    )
    SentenceLemma.create(sentence=sentence, lemma=lemma)
    return lemma, sentence


def test_practising_a_folder(client, monkeypatch):
    profile = Profile.create(user_id=USER_ID)

    def log_in():
        from flask import g

        g.user, g.user_id, g.profile = {"id": profile.user_id}, profile.user_id, profile
        return True

    monkeypatch.setattr("utils.auth_utils._attempt_authentication_and_set_g", log_in)
    folder = Sourcedir.create(path="Animals", target_language_code="el")
    other_folder = Sourcedir.create(path="Food", target_language_code="el")
    dog, dog_sentence = _word("σκύλος", folder)
    _, cat_sentence = _word("γάτα", folder)
    _word("ψωμί", other_folder)
    in_folder = f"?sourcedir={folder.slug}"

    landing = client.get(f"{API}/landing{in_folder}").get_json()
    assert landing["lemma_count"] == 2
    assert landing["sourcedir"]["name"] == "Animals"

    def slugs_offered():
        cards = [client.get(f"{API}/random{in_folder}").get_json() for _ in range(20)]
        return {card["slug"] for card in cards}

    assert slugs_offered() <= {dog_sentence.slug, cat_sentence.slug}

    # A word that the reader has chosen to ignore doesn't come up
    UserLemma.ignore_lemma(profile.user_id, dog)
    assert slugs_offered() == {cat_sentence.slug}

    card = client.get(f"{API}/sentence/{cat_sentence.slug}{in_folder}").get_json()
    assert card["text"] == "Να γάτα"
    assert card["lemma_count"] == 2
    assert [word["word"] for word in card["recognized_words"]] == ["γάτα"]
    assert client.get(card["audio_url"]).status_code == 200


def test_nothing_to_practise_is_a_404_that_says_why(client):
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
    assert "Sourcedir not found" in error("el/flashcards/landing?sourcedir=missing")

    empty = Sourcedir.create(path="Empty", target_language_code="el")
    assert "vocabulary" in error(f"el/flashcards/random?sourcedir={empty.slug}")
    # The page that says so has to load too
    landing = client.get(f"{API}/landing?sourcedir={empty.slug}")
    assert (landing.status_code, landing.get_json()["lemma_count"]) == (200, 0)
