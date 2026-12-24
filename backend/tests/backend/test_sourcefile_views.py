import pytest
from io import BytesIO
from pathlib import Path
from urllib.parse import quote
from db_models import (
    Lemma,
    Sourcedir,
    Sourcefile,
    SourcefileWordform,
    Wordform,
)
from tests.fixtures_for_tests import (
    TEST_TARGET_LANGUAGE_CODE,
    TEST_IMAGE_PATH_PNG,
)
from tests.backend.utils_for_testing import build_url_with_query
from utils.vocab_llm_utils import extract_tokens
from views.sourcedir_api import upload_sourcedir_new_sourcefile_api
from utils.error_utils import GENERIC_ERROR_MESSAGE
from views.sourcefile_api import (
    process_individual_words_api,
    delete_sourcefile_api,
    rename_sourcefile_api,
    generate_sourcefile_audio_api,
    create_sourcefile_from_text_api,
)

def test_uploaded_files_are_sent_whole_or_in_part(client, monkeypatch, tmp_path):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    folder = Sourcedir.create(path="Φωτογραφίες", target_language_code="el")

    def file(filename, sourcefile_type, **content):
        slug = Sourcefile.create(
            sourcedir=folder,
            filename=filename,
            sourcefile_type=sourcefile_type,
            text_target="",
            text_english="",
            metadata={},
            **content,
        ).slug
        return f"/language/el/source/{folder.slug}/{slug}"

    image = file("γάτα می\u200cروم.PNG", "image", image_data=b"a picture")
    audio = file("song.mp3", "audio", audio_data=b"some sound")
    text = file("story.txt", "text", audio_data=b"read aloud")
    # Renaming a file doesn't refuse this
    two_lines = file("two\r\nlines.mp3", "audio", audio_data=b"")

    shown = client.get(f"{image}/view")
    assert (shown.data, shown.mimetype) == (b"a picture", "image/png")
    assert client.get(f"{audio}/view").data == b"some sound"
    spoken = client.get(f"{text}/audio")
    assert (spoken.data, spoken.mimetype) == (b"read aloud", "audio/mpeg")

    download = client.get(f"{image}/download")
    assert download.data == b"a picture"
    disposition = download.headers["Content-Disposition"]
    assert disposition.startswith("attachment")
    assert quote("γάτα می\u200cروم.PNG") in disposition

    for action in ("view", "download", "audio"):
        assert client.get(f"{two_lines}/{action}").status_code == 200

    # What a browser asks for when the listener skips ahead
    part = client.get(f"{audio}/view", headers={"Range": "bytes=5-"})
    assert (part.status_code, part.data) == (206, b"sound")

    for missing in (f"{text}/view", f"{image}/audio", f"/language/el/source/{folder.slug}/no/download"):
        assert client.get(missing).status_code == 404
    assert client.get(f"/language/fr{image[12:]}/view").status_code == 404

    assert list(tmp_path.iterdir()) == []  # no copies left on the server


def test_moving_between_the_files_of_a_folder(client):
    folder = Sourcedir.create(path="Folder", target_language_code="el")
    slugs = {
        name: Sourcefile.create(
            sourcedir=folder,
            filename=name,
            sourcefile_type="text",
            text_target="",
            text_english="",
            metadata={},
        ).slug
        for name in ("c.txt", "B.txt", "a.txt")
    }

    def navigation(name):
        url = f"/api/lang/sourcefile/el/{folder.slug}/{slugs[name]}/text"
        found = client.get(url).get_json()["navigation"]
        return (
            found["current_position"],
            found["prev_slug"],
            found["next_slug"],
            found["is_first"],
            found["is_last"],
        )

    # In alphabetical order, whatever the capitals
    a, b, c = slugs["a.txt"], slugs["B.txt"], slugs["c.txt"]
    assert navigation("a.txt") == (1, None, b, True, False)
    assert navigation("B.txt") == (2, a, c, False, False)
    assert navigation("c.txt") == (3, b, None, False, True)


def test_delete_sourcefile(as_admin, client):
    """Test deleting a source file."""
    # Create test sourcedir and sourcefile with language code
    sourcedir = Sourcedir.create(
        path="test_dir", target_language_code=TEST_TARGET_LANGUAGE_CODE
    )
    sourcefile = Sourcefile.create(
        sourcedir=sourcedir,
        filename="test.txt",
        text_target="test",
        text_english="test",
        image_data=b"test content",
        audio_data=b"test audio content",
        metadata={"words": [{"lemma": "test"}]},
        sourcefile_type="image",
    )

    # Test the HTTP endpoint using build_url_with_query
    from tests.backend.utils_for_testing import build_url_with_query

    url = build_url_with_query(
        client,
        delete_sourcefile_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
        sourcefile_slug=sourcefile.slug,
    )

    # Test successful deletion
    response = client.delete(url)
    assert response.status_code == 204
    assert (
        not Sourcefile.select()
        .where(Sourcefile.sourcedir == sourcedir, Sourcefile.filename == "test.txt")
        .exists()
    )

    # Test deleting non-existent file
    url = build_url_with_query(
        client,
        delete_sourcefile_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
        sourcefile_slug="nonexistent-txt",
    )

    response = client.delete(url)
    assert response.status_code == 404

    # Test deleting from non-existent directory
    url = build_url_with_query(
        client,
        delete_sourcefile_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug="nonexistent_dir",
        sourcefile_slug="test.txt",
    )

    response = client.delete(url)
    assert response.status_code == 404


def test_extract_tokens():
    """Test the token extraction function."""
    # Test basic Greek text
    text = "Καλημέρα σας! Πώς είστε;"
    tokens = extract_tokens(text)
    assert tokens == {"καλημερα", "σας", "πως", "ειστε"}

    # Test mixed case
    text = "ΚΑΛΗΜΕΡΑ καλημέρα ΚαΛηΜέΡα"
    tokens = extract_tokens(text)
    assert tokens == {"καλημερα"}  # All forms should normalize to the same token

    # Test with punctuation and numbers
    text = "Το τηλέφωνο είναι 123-456. Ευχαριστώ!"
    tokens = extract_tokens(text)
    assert tokens == {"το", "τηλεφωνο", "ειναι", "ευχαριστω"}

    # Test empty and None input
    assert extract_tokens("") == set()
    assert extract_tokens(None) == set()

    # Test with non-Greek characters
    text = "Hello Καλημέρα World"
    tokens = extract_tokens(text)
    assert tokens == {"καλημερα"}  # Should only extract Greek words


def test_rename_sourcefile(as_admin, client):
    """Test renaming a source file."""
    # Create test sourcedir and sourcefile
    sourcedir = Sourcedir.create(
        path="test_dir", target_language_code=TEST_TARGET_LANGUAGE_CODE
    )
    sourcefile = Sourcefile.create(
        sourcedir=sourcedir,
        filename="test.txt",
        text_target="test",
        text_english="test",
        image_data=b"test content",
        audio_data=b"test audio content",
        metadata={"words": [{"lemma": "test"}]},
        sourcefile_type="image",
    )
    original_slug = sourcefile.slug

    # Already imported the API function rename_sourcefile_api

    # Test successful rename using build_url_with_query
    url = build_url_with_query(
        client,
        rename_sourcefile_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
        sourcefile_slug=original_slug,
    )

    response = client.put(
        url,
        json={"new_name": "new_test.txt"},
    )
    assert response.status_code == 200
    data = response.get_json()
    assert data["new_name"] == "new_test.txt"
    assert "new_slug" in data
    assert data["new_slug"] == "new-test-txt"  # Verify expected slug format

    # Verify file was renamed in database
    sourcefile = Sourcefile.get(
        Sourcefile.sourcedir == sourcedir,
        Sourcefile.filename == "new_test.txt",
    )
    assert sourcefile.filename == "new_test.txt"
    assert sourcefile.slug == "new-test-txt"
    assert sourcefile.slug != original_slug  # Verify slug was changed

    # Test nonexistent file
    url = build_url_with_query(
        client,
        rename_sourcefile_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
        sourcefile_slug="nonexistent-txt",
    )

    response = client.put(
        url,
        json={"new_name": "new_nonexistent.txt"},
    )
    assert response.status_code == 404

    # Test invalid filename
    url = build_url_with_query(
        client,
        rename_sourcefile_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
        sourcefile_slug="new-test-txt",
    )

    response = client.put(
        url,
        json={"new_name": ""},
    )
    assert response.status_code == 400

    # Test changing extension
    url = build_url_with_query(
        client,
        rename_sourcefile_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
        sourcefile_slug="new-test-txt",
    )

    response = client.put(
        url,
        json={"new_name": "test.jpg"},
    )
    assert response.status_code == 400

    # Test duplicate filename
    other_file = Sourcefile.create(
        sourcedir=sourcedir,
        filename="existing.txt",
        text_target="test",
        text_english="test",
        image_data=b"test content",
        metadata={"words": []},  # Add default metadata
        sourcefile_type="image",  # Add required field
    )

    url = build_url_with_query(
        client,
        rename_sourcefile_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
        sourcefile_slug="new-test-txt",
    )

    response = client.put(
        url,
        json={"new_name": "existing.txt"},
    )
    assert response.status_code == 409


def test_sourcefile_slug_generation(client, fixture_for_testing_db):
    """Test that sourcefile slugs are generated correctly."""
    # Create test sourcedir
    sourcedir = Sourcedir.create(
        path="test_dir",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )

    # Test basic slug generation
    sourcefile = Sourcefile.create(
        sourcedir=sourcedir,
        filename="Test File.jpg",
        text_target="test",
        text_english="test",
        image_data=b"test content",
        metadata={},
        sourcefile_type="image",
    )
    assert sourcefile.slug == "test-file-jpg"

    # Test that slugs are unique per sourcedir
    with pytest.raises(Exception):
        Sourcefile.create(
            sourcedir=sourcedir,
            filename="test_file.jpg",  # Different format but same expected slug
            text_target="test",
            text_english="test",
            image_data=b"test content",
            metadata={},
            sourcefile_type="image",
        )

    # Test that same filename can be used in different sourcedirs
    sourcedir2 = Sourcedir.create(
        path="test_dir2",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    sourcefile3 = Sourcefile.create(
        sourcedir=sourcedir2,
        filename="Test File.jpg",
        text_target="test",
        text_english="test",
        image_data=b"test content",
        metadata={},
        sourcefile_type="image",
    )
    assert sourcefile3.slug == "test-file-jpg"  # Same slug is ok in different sourcedir


def test_create_sourcefile_from_text(client, fixture_for_testing_db):
    """Test creating a sourcefile from text."""
    # Create test sourcedir
    sourcedir = Sourcedir.create(
        path="test_dir",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )

    # Already imported the API function create_sourcefile_from_text_api

    # Test successful creation using build_url_with_query
    url = build_url_with_query(
        client,
        create_sourcefile_from_text_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
    )

    response = client.post(
        url,
        json={
            "title": "Test Title",
            "text_target": "Test content in target language",
        },
    )
    assert response.status_code == 200
    data = response.get_json()
    assert data["filename"] == "test-title.txt"

    # Verify file was created correctly
    sourcefile = Sourcefile.get(
        Sourcefile.sourcedir == sourcedir,
        Sourcefile.filename == "test-title.txt",
    )
    assert sourcefile.text_target == "Test content in target language"
    assert sourcefile.sourcefile_type == "text"
    assert sourcefile.image_data is None

    # Test missing title
    response = client.post(
        url,
        json={
            "text_target": "Test content",
        },
    )
    assert response.status_code == 400
    assert b"Title is required" in response.data

    # Test missing text
    response = client.post(
        url,
        json={
            "title": "Test Title",
        },
    )
    assert response.status_code == 400
    assert b"Text content is required" in response.data

    # Test duplicate filename
    response = client.post(
        url,
        json={
            "title": "Test Title",  # Will generate same filename
            "text_target": "Different content",
        },
    )
    assert response.status_code == 409
    assert b"already exists" in response.data


def test_generate_sourcefile_audio(as_admin, client, fixture_for_testing_db, elevenlabs):
    """Test generating audio for a sourcefile using ElevenLabs."""

    # Create test sourcedir and sourcefile
    sourcedir = Sourcedir.create(
        path="test_dir_audio",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    sourcefile = Sourcefile.create(
        sourcedir=sourcedir,
        filename="test.txt",
        text_target="Test text for audio generation",
        text_english="Test translation",
        metadata={},
        sourcefile_type="text",
    )

    # Already imported the API function generate_sourcefile_audio_api

    # Test successful audio generation
    url = build_url_with_query(
        client,
        generate_sourcefile_audio_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
        sourcefile_slug=sourcefile.slug,
    )

    response = client.post(url)
    assert response.status_code == 204

    # Verify audio was stored in database
    sourcefile = Sourcefile.get_by_id(sourcefile.id)
    assert sourcefile.audio_data is not None
    # Don't check exact content - just confirm it has content
    assert len(bytes(sourcefile.audio_data)) > 0

    # Test sourcefile not found
    url_nonexistent = build_url_with_query(
        client,
        generate_sourcefile_audio_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
        sourcefile_slug="nonexistent",
    )

    response = client.post(url_nonexistent)
    assert response.status_code == 404

    # Test sourcefile with no text
    empty_sourcefile = Sourcefile.create(
        sourcedir=sourcedir,
        filename="empty.txt",
        text_target="",
        text_english="",
        metadata={},
        sourcefile_type="text",
    )

    url_empty = build_url_with_query(
        client,
        generate_sourcefile_audio_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
        sourcefile_slug=empty_sourcefile.slug,
    )

    response = client.post(url_empty)
    assert response.status_code == 400
    assert b"No text content available for audio generation" in response.data

    # ElevenLabs refuses: say why, and keep the recording there was
    before = bytes(Sourcefile.get_by_id(sourcefile.id).audio_data)
    elevenlabs.credit = 0
    response = client.post(url)
    assert response.status_code == 502
    assert "isn't available" in response.get_json()["message"]
    assert bytes(Sourcefile.get_by_id(sourcefile.id).audio_data) == before


def test_delete_sourcefile_with_wordforms(as_admin, client):
    """Test deleting a source file that has associated wordforms."""
    # Import the view function we need
    from views.sourcefile_api import delete_sourcefile_api

    # Create test sourcedir and sourcefile with language code
    sourcedir = Sourcedir.create(
        path="test_dir", target_language_code=TEST_TARGET_LANGUAGE_CODE
    )
    sourcefile = Sourcefile.create(
        sourcedir=sourcedir,
        filename="test.txt",
        text_target="test",
        text_english="test",
        image_data=b"test content",
        audio_data=b"test audio content",
        metadata={"words": [{"lemma": "test"}]},
        sourcefile_type="image",
    )

    # Create a lemma and wordform
    lemma = Lemma.create(
        lemma="test",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        part_of_speech="noun",
        translations=["test"],
    )
    wordform = Wordform.create(
        wordform="test",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        lemma_entry=lemma,
        part_of_speech="noun",
        translations=["test"],
        is_lemma=True,
    )

    # Create the SourcefileWordform association
    SourcefileWordform.create(
        sourcefile=sourcefile,
        wordform=wordform,
        centrality=1.0,
        ordering=1,
    )

    # Test deletion using build_url_with_query
    url = build_url_with_query(
        client,
        delete_sourcefile_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
        sourcefile_slug=sourcefile.slug,
    )

    response = client.delete(url)
    assert response.status_code == 204
    assert (
        not Sourcefile.select()
        .where(Sourcefile.sourcedir == sourcedir, Sourcefile.filename == "test.txt")
        .exists()
    )
    # Verify the wordform still exists but the association is gone
    assert Wordform.select().where(Wordform.wordform == "test").exists()
    assert (
        not SourcefileWordform.select()
        .where(SourcefileWordform.wordform == wordform)
        .exists()
    )


def test_process_individual_words(client, fixture_for_testing_db, monkeypatch):
    """One word fails, and the other is still processed."""

    def process(lemma, target_language_code, lemma_id):
        if lemma == "broken":
            raise RuntimeError("secret detail")

    monkeypatch.setattr("views.sourcefile_api._process_individual_lemma", process)
    # Create test data
    with fixture_for_testing_db.bind_ctx(
        [Sourcedir, Sourcefile, Wordform, Lemma, SourcefileWordform]
    ):
        # Create sourcedir and sourcefile
        sourcedir = Sourcedir.create(
            path="test_dir",
            target_language_code=TEST_TARGET_LANGUAGE_CODE,
        )
        sourcefile = Sourcefile.create(
            sourcedir=sourcedir,
            filename="test.txt",
            text_target="test content",
            text_english="test translation",
            metadata={},
            sourcefile_type="text",
        )

        for ordering, word in enumerate(["test", "broken"], start=1):
            lemma = Lemma.create(
                lemma=word, target_language_code=TEST_TARGET_LANGUAGE_CODE
            )
            wordform = Wordform.create(
                wordform=word,
                target_language_code=TEST_TARGET_LANGUAGE_CODE,
                lemma_entry=lemma,
            )
            SourcefileWordform.create(
                sourcefile=sourcefile, wordform=wordform, ordering=ordering
            )
        # A wordform needn't have a lemma
        SourcefileWordform.create(
            sourcefile=sourcefile,
            wordform=Wordform.create(
                wordform="orphan", target_language_code=TEST_TARGET_LANGUAGE_CODE
            ),
            ordering=3,
        )

        # Process individual words using build_url_with_query
        url = build_url_with_query(
            client,
            process_individual_words_api,
            target_language_code=TEST_TARGET_LANGUAGE_CODE,
            sourcedir_slug=sourcedir.slug,
            sourcefile_slug=sourcefile.slug,
        )

        response = client.post(url)
        assert response.status_code == 200
        assert response.get_json() == {
            "success": False,
            "processed": ["test"],
            "failed": [{"lemma": "broken", "reason": GENERIC_ERROR_MESSAGE}],
        }


def test_upload_png_file(client, fixture_for_testing_db):
    """Test uploading a PNG file."""
    # Create test sourcedir
    sourcedir = Sourcedir.create(
        path="test_dir_png", target_language_code=TEST_TARGET_LANGUAGE_CODE
    )

    # Not relative to the current directory, so that the tests can be run from anywhere
    backend = Path(__file__).resolve().parents[2]
    png_content = (backend / TEST_IMAGE_PATH_PNG).read_bytes()

    # Get URL for upload endpoint
    upload_url = build_url_with_query(
        client,
        upload_sourcedir_new_sourcefile_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
    )

    data = {
        "files[]": (BytesIO(png_content), "test.png"),
    }

    # Don't follow redirects
    response = client.post(
        upload_url,
        data=data,
        follow_redirects=False,
    )
    assert response.status_code in [200, 302]

    # Get the created sourcefile
    sourcefile = Sourcefile.get(
        Sourcefile.sourcedir == sourcedir,
        Sourcefile.filename == "test.png",
    )
    assert sourcefile.sourcefile_type == "image"
    assert bytes(sourcefile.image_data) == png_content
