"""Test flashcard views."""

import pytest
from db_models import (
    Lemma,
    SentenceLemma,
    Sourcedir,
    Sourcefile,
    SourcefileWordform,
    Wordform,
)
from tests.fixtures_for_tests import TEST_TARGET_LANGUAGE_CODE, create_test_sentence
from views.flashcard_views import (
    random_flashcard_vw,
    flashcard_sentence_vw,
)
from tests.backend.utils_for_testing import build_url_with_query


@pytest.fixture
def test_sourcefile(fixture_for_testing_db):
    """Create a test sourcefile with a test lemma."""
    sourcedir = Sourcedir.create(
        path="test_dir",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        slug="test-dir",
    )
    sourcefile = Sourcefile.create(
        filename="test.jpg",
        sourcedir=sourcedir,
        slug="test-jpg",
        sourcefile_type="image",
        text_target="",
        text_english="",
        metadata={},
    )
    return sourcefile


@pytest.fixture
def test_sentence_with_sourcefile(fixture_for_testing_db, test_sourcefile):
    """Create a test sentence with a test lemma and associate it with a sourcefile."""
    sentence = create_test_sentence(fixture_for_testing_db)

    # Create test lemma and associate it with the sentence
    lemma = Lemma.create(
        lemma="test",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        translations=["test"],
        part_of_speech="noun",
    )
    SentenceLemma.create(sentence=sentence, lemma=lemma)

    # Create wordform and associate with sourcefile
    wordform = Wordform.create(
        wordform="test",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        lemma_entry=lemma,
    )
    SourcefileWordform.create(sourcefile=test_sourcefile, wordform=wordform)

    return sentence


def test_random_flashcard(client, test_sentence_with_sourcefile, test_sourcefile):
    """Test the random flashcard redirect."""
    # Test basic redirect
    url = build_url_with_query(
        client,
        random_flashcard_vw,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    response = client.get(url, follow_redirects=False)
    assert response.status_code == 302

    # Get the expected sentence URL
    expected_url = build_url_with_query(
        client,
        flashcard_sentence_vw,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        slug=test_sentence_with_sourcefile.slug,
    )
    assert expected_url in response.location

    # Test with sourcefile parameter
    url = build_url_with_query(
        client,
        random_flashcard_vw,
        query_params={"sourcefile": test_sourcefile.slug},
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    response = client.get(url, follow_redirects=False)
    assert response.status_code == 302
    assert expected_url in response.location

    # Test when no sentences exist
    test_sentence_with_sourcefile.delete_instance()
    url = build_url_with_query(
        client,
        random_flashcard_vw,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    response = client.get(url)
    assert response.status_code == 404
    # Message text is implementation-specific; just assert 404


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
    from db_models import Lemma, Wordform
    from utils.flashcard_utils import get_flashcard_sentence_data

    sentence = create_test_sentence(fixture_for_testing_db)

    # create_test_sentence already makes the "σπίτι" lemma, so reuse it.
    lemma, _ = Lemma.get_or_create(
        lemma="σπίτι",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        defaults={"part_of_speech": "noun", "translations": ["house"]},
    )
    for wordform_text in ("σπίτι", "μεγάλο"):
        Wordform.create(
            wordform=wordform_text,
            target_language_code=TEST_TARGET_LANGUAGE_CODE,
            lemma_entry=lemma,
            translations=["house"],
        )
    # Present in the language but absent from the sentence: must not be returned.
    Wordform.create(
        wordform="θάλασσα",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        lemma_entry=lemma,
        translations=["sea"],
    )

    with client.application.test_request_context():
        data = get_flashcard_sentence_data(
            target_language_code=TEST_TARGET_LANGUAGE_CODE, slug=sentence.slug
        )

    assert "error" not in data
    recognised = {w["word"] for w in data["recognized_words"]}
    assert "σπίτι" in recognised
    assert "μεγάλο" in recognised
    assert "θάλασσα" not in recognised
