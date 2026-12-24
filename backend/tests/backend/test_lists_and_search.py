"""The lists of words and phrases, and the search, through the API that the site uses."""

from datetime import datetime, timedelta
from urllib.parse import quote

import pytest

from db_models import Lemma, Phrase, Sourcedir, Sourcefile, Wordform


def _names(client, path, key):
    response = client.get(f"/api/lang/{path}")
    assert response.status_code == 200
    return [item[key] for item in response.get_json()]


def test_lists_are_sorted_and_keep_to_one_language(client):
    now = datetime(2026, 1, 1)
    # In no order at all: alphabetical is beta, Gamma, omega, whatever the capitals
    for days, (text, commonality) in enumerate(
        [("Gamma", 0.9), ("beta", 0.1), ("omega", 0.5)]
    ):
        when = {"created_at": now, "updated_at": now + timedelta(days=days)}
        lemma = Lemma.create(
            lemma=text,
            target_language_code="el",
            translations=["?"],
            commonality=commonality,
        )
        # Saving sets the time, so change it afterwards
        Lemma.update(**when).where(Lemma.id == lemma.id).execute()
        wordform = Wordform.create(
            wordform=text, target_language_code="el", lemma_entry=lemma
        )
        Wordform.update(**when).where(Wordform.id == wordform.id).execute()
        phrase = Phrase.create(
            canonical_form=text.lower(),
            target_language_code="el",
            raw_forms=[text],
            translations=["?"],
            part_of_speech="noun",
        )
        Phrase.update(**when).where(Phrase.id == phrase.id).execute()
    Lemma.create(lemma="chat", target_language_code="fr", translations=["cat"])
    Wordform.create(wordform="chat", target_language_code="fr")
    Phrase.create(
        canonical_form="chat",
        target_language_code="fr",
        raw_forms=["chat"],
        translations=["cat"],
        part_of_speech="noun",
    )

    alphabetical, newest = ["beta", "Gamma", "omega"], ["omega", "beta", "Gamma"]
    common = ["Gamma", "omega", "beta"]
    for path, key in (("lemma/el/lemmas", "lemma"), ("word/el/wordforms", "wordform")):
        assert _names(client, path, key) == alphabetical
        assert _names(client, f"{path}?sort=date", key) == newest
        assert _names(client, f"{path}?sort=commonality", key) == common
    phrases = "phrase/el/phrases"
    assert _names(client, phrases, "canonical_form") == ["beta", "gamma", "omega"]
    assert _names(client, f"{phrases}?sort=date", "canonical_form") == [
        "omega",
        "beta",
        "gamma",
    ]


def test_list_of_folders(client):
    # The newest is last in the alphabet, which is not the order that `date` gives
    Sourcedir.create(path="empty", target_language_code="el")
    full = Sourcedir.create(path="full", target_language_code="el")
    Sourcedir.create(path="french", target_language_code="fr")
    Sourcefile.create(
        sourcedir=full,
        filename="a.txt",
        sourcefile_type="text",
        text_target="",
        text_english="",
        metadata={},
    )

    folders = client.get("/api/lang/sourcedir/el/sources?sort=alpha").get_json()

    assert [
        (folder["name"], folder["is_empty"], folder["statistics"]["file_count"])
        for folder in folders["sources"]
    ] == [("empty", True, 0), ("full", False, 1)]


def _match(wordform):
    return {
        "target_language_wordform": wordform,
        "target_language_lemma": wordform,
        "part_of_speech": "noun",
        "english": ["example"],
        "inflection_type": "nominative",
    }


@pytest.mark.parametrize(
    "greek, english, misspellings, status",
    [
        (["παράδειγμα"], [], None, "found"),
        ([], ["παράδειγμα"], None, "found"),
        (["παράδειγμα"], ["υπόδειγμα"], None, "multiple_matches"),
        ([], [], ["παράδειγμα"], "multiple_matches"),
        ([], [], None, "invalid"),
    ],
)
def test_search_for_a_new_word(
    client, monkeypatch, greek, english, misspellings, status
):
    answer = {
        "target_language_results": {
            "matches": [_match(word) for word in greek],
            "possible_misspellings": misspellings,
        },
        "english_results": {
            "matches": [_match(word) for word in english],
            "possible_misspellings": None,
        },
    }
    monkeypatch.setattr(
        "utils.vocab_llm_utils.quick_search_for_wordform", lambda *args: (answer, {})
    )

    result = client.get("/api/lang/el/unified_search?q=something").get_json()

    assert result["status"] == status
    saved = [wordform.wordform for wordform in Wordform.select()]
    if status == "found":
        # Saved under the word that was found, not the one that was typed
        assert result["data"]["wordform_metadata"]["wordform"] == "παράδειγμα"
        assert saved == ["παράδειγμα"]
    else:
        assert saved == []
    if status == "multiple_matches":
        assert result["data"]["target_language_results"] == (
            answer["target_language_results"]
        )
        assert result["data"]["english_results"] == answer["english_results"]


def test_search_gives_the_address_of_the_page_for_the_word(client):
    for word in ("γάτα", "τι;", "50%"):
        result = client.get(f"/api/lang/el/search/{quote(word)}").get_json()
        assert result["redirect_url"] == f"/language/el/wordform/{quote(word)}"
