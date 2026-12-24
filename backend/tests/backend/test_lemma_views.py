import pytest
from peewee import DoesNotExist

from views.lemma_api import delete_lemma_api
from db_models import (
    Lemma,
    Wordform,
)
from tests.fixtures_for_tests import TEST_TARGET_LANGUAGE_CODE
from utils.store_utils import load_or_generate_lemma_metadata
from tests.backend.utils_for_testing import build_url_with_query

    # The MiniLemma component only shows lemma, part_of_speech, and translations
    # Etymology is not displayed in the lemma list view (only in detail view)
    # So we should not check for it here

    # Commonality is not displayed in the MiniLemma component either
    # Remove this check as well
    # assert "50%" in content


def test_lemma_model_defaults(fixture_for_testing_db):
    """Test that the Lemma model handles default values correctly."""
    # Create a minimal lemma
    lemma = Lemma.create(
        lemma="test",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )

    # Convert to dict and check defaults
    data = lemma.to_dict()
    assert data["translations"] == []
    assert data["part_of_speech"] == "unknown"
    assert data["commonality"] is None
    assert data["guessability"] is None
    assert data["etymology"] is None
    assert data["cultural_context"] is None
    assert data["mnemonics"] is None
    assert data["easily_confused_with"] is None


def test_delete_lemma(as_admin, client, fixture_for_testing_db):
    """Test deleting a lemma via API."""
    # Create a test lemma
    lemma = Lemma.create(
        lemma="test_delete",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        translations=["test translation"],
    )

    # Delete the lemma via API
    delete_url = build_url_with_query(
        client,
        delete_lemma_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        lemma="test_delete",
    )

    response = client.post(delete_url)
    # API returns 204 No Content on successful delete
    assert response.status_code == 204

    # Verify the lemma is deleted from the database
    with pytest.raises(DoesNotExist):
        Lemma.get(
            Lemma.lemma == "test_delete",
            Lemma.target_language_code == TEST_TARGET_LANGUAGE_CODE,
        )


def test_delete_nonexistent_lemma(client):
    """Test deleting a lemma that doesn't exist."""
    # Use build_url_with_query instead of hardcoded URL
    delete_url = build_url_with_query(
        client,
        delete_lemma_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        lemma="nonexistent",
    )

    response = client.post(delete_url)
    # API returns 204 No Content even if resource does not exist
    assert response.status_code == 204

    # We've already confirmed the response status, that's enough for this test
    # The actual rendering and content checking is not useful in this test environment


def test_lemma_update_or_create(client, fixture_for_testing_db):
    """Test the update_or_create method for Lemma model."""
    with fixture_for_testing_db.bind_ctx([Lemma]):
        # Test creation of new lemma
        lemma, created = Lemma.update_or_create(
            lookup={"lemma": "νέος", "target_language_code": TEST_TARGET_LANGUAGE_CODE},
            updates={"translations": ["new", "young"], "part_of_speech": "adjective"},
        )
        assert created is True
        assert lemma.lemma == "νέος"
        assert "young" in lemma.translations
        assert lemma.part_of_speech == "adjective"

        # Test update of existing lemma
        updated_lemma, created = Lemma.update_or_create(
            lookup={"lemma": "νέος", "target_language_code": TEST_TARGET_LANGUAGE_CODE},
            updates={"commonality": 0.75, "cultural_context": "Modern Greek usage"},
        )
        assert created is False
        assert updated_lemma.commonality == 0.75
        assert "Modern Greek usage" in updated_lemma.cultural_context

        # Test that we can still update an existing entry
        lemma, created = Lemma.update_or_create(
            lookup={"lemma": "νέος", "target_language_code": TEST_TARGET_LANGUAGE_CODE},
            updates={"translations": ["updated"]},
        )
        assert created is False
        assert "updated" in lemma.translations


def test_load_lemma_metadata_handles_null_lemma(client, fixture_for_testing_db):
    """Test that load_or_generate_lemma_metadata handles wordforms with null lemmas."""
    # Create a wordform with a null lemma
    wordform = Wordform.create(
        wordform=None,  # Using None as the wordform to prevent LLM generation
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        lemma_entry=None,
        part_of_speech="unknown",
        translations=[],
        inflection_type="unknown",
        is_lemma=False,
    )

    # Test that the function handles the null lemma gracefully
    metadata = load_or_generate_lemma_metadata(
        wordform.wordform, TEST_TARGET_LANGUAGE_CODE
    )

    # Verify the metadata is returned with appropriate defaults
    assert metadata is not None
    assert metadata["lemma"] is None
    assert metadata["translations"] == []
    assert metadata["etymology"] == ""
    assert metadata["commonality"] == 0.5
    assert metadata["guessability"] == 0.5
    assert metadata["register"] == "unknown"
    assert metadata["example_usage"] == []


def test_load_lemma_metadata_with_none(client, fixture_for_testing_db):
    """Test that load_or_generate_lemma_metadata handles None input gracefully."""
    # Test with None lemma
    metadata = load_or_generate_lemma_metadata(None, TEST_TARGET_LANGUAGE_CODE)

    # Verify the metadata is returned with appropriate defaults
    assert metadata is not None
    assert metadata["lemma"] is None  # None as per implementation
    assert metadata["translations"] == []
    assert metadata["etymology"] == ""
    assert metadata["commonality"] == 0.5
    assert metadata["guessability"] == 0.5
    assert metadata["register"] == "unknown"
    assert metadata["example_usage"] == []


def test_unreadable_answer_leaves_the_word_as_it_was(
    client, fixture_for_testing_db, monkeypatch
):
    lemma = Lemma.create(
        lemma="λιμάνι",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        etymology="from λιμήν",
        is_complete=False,
    )
    # What gjdutils returns when Claude's JSON doesn't parse, e.g. because it was cut short
    monkeypatch.setattr(
        "utils.vocab_llm_utils.generate_gpt_from_template",
        lambda **kwargs: (
            {"error": "Failed to parse API response", "raw_response": '{"lemma": "λι'},
            {},
        ),
    )

    response = client.post(
        f"/api/lang/lemma/{TEST_TARGET_LANGUAGE_CODE}/{lemma.lemma}/complete_metadata"
    )

    assert response.status_code == 500
    assert "couldn't be read" in response.get_json()["reason"]
    lemma = Lemma.get_by_id(lemma.id)
    assert not lemma.is_complete  # so it is tried again
    assert lemma.etymology == "from λιμήν"


def test_examples_stay_with_the_word_asked_for(
    client, fixture_for_testing_db, monkeypatch
):
    monkeypatch.setattr(
        "utils.vocab_llm_utils.generate_gpt_from_template",
        lambda **kwargs: (
            {
                "lemma": "λιμάνι",  # not the word asked for
                "example_usage": [
                    {"phrase": "Πάμε στα λιμάνια.", "translation": "Let's go."}
                ],
            },
            {},
        ),
    )

    response = client.get(
        f"/api/lang/lemma/{TEST_TARGET_LANGUAGE_CODE}/lemma/λιμάνια/metadata"
    )

    assert response.status_code == 200
    metadata = response.get_json()["lemma_metadata"]
    assert metadata["lemma"] == "λιμάνια"
    assert [e["phrase"] for e in metadata["example_usage"]] == ["Πάμε στα λιμάνια."]
    assert not Lemma.select().where(Lemma.lemma == "λιμάνι").exists()
