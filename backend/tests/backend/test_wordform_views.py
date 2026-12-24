import pytest
from peewee import DoesNotExist

from views.wordform_api import delete_wordform_api
from db_models import Wordform
from tests.fixtures_for_tests import (
    TEST_TARGET_LANGUAGE_CODE,
    create_test_lemma,
    create_test_wordform,
)
from tests.backend.utils_for_testing import build_url_with_query


def test_delete_wordform(as_admin, client, fixture_for_testing_db):
    """Test deleting a wordform."""
    # Create test data
    lemma = create_test_lemma(fixture_for_testing_db)
    wordform = create_test_wordform(fixture_for_testing_db, lemma)

    # Delete the wordform
    delete_url = build_url_with_query(
        client,
        delete_wordform_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        wordform=wordform.wordform,
    )
    response = client.post(delete_url)
    # API returns 204 No Content on successful delete
    assert response.status_code == 204

    # Verify the wordform is deleted from the database
    with pytest.raises(DoesNotExist):
        Wordform.get(
            Wordform.wordform == wordform.wordform,
            Wordform.target_language_code == TEST_TARGET_LANGUAGE_CODE,
        )


def test_delete_nonexistent_wordform(client):
    """Test deleting a wordform that doesn't exist."""
    url = build_url_with_query(
        client,
        delete_wordform_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        wordform="nonexistent",
    )
    response = client.post(url)
    # API returns 204 No Content even if resource does not exist
    assert response.status_code == 204
