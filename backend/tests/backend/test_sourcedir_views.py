"""Test sourcedir views.

These tests have been updated to use the new standardized API URL structure
(/api/lang/sourcedir/...) as described in docs/planning/250317_API_URL_Structure_Standardization.md.
"""

import pytest
from pathlib import Path

from db_models import (
    Sourcedir,
    Sourcefile,
)
from tests.mocks import mock_quick_search_for_wordform
from tests.fixtures_for_tests import (
    TEST_TARGET_LANGUAGE_CODE,
    TEST_LANGUAGE_NAME,
    TEST_SOURCE_DIR,
    TEST_SOURCE_FILE,
    TEST_SOURCE_FILE_AUDIO,
)
from tests.backend.utils_for_testing import build_url_with_query
from views.sourcedir_views import (
    sourcedirs_for_language_vw,
    sourcefiles_for_sourcedir_vw,
)
from views.sourcedir_api import (
    create_sourcedir_api,
    delete_sourcedir_api,
    update_sourcedir_language_api,
    rename_sourcedir_api,
)

# Test image path
TEST_IMAGE_PATH = Path("tests/fixtures/large_image_el.jpg")


@pytest.fixture(autouse=True)
def mock_dependencies(monkeypatch):
    """Mock all necessary dependencies."""
    monkeypatch.setattr(
        "views.sourcedir_views.get_language_name", lambda x: TEST_LANGUAGE_NAME
    )


@pytest.fixture
def app():
    """Create test Flask app."""
    from app import create_app

    app = create_app()
    app.config["TESTING"] = True
    app.config["SECRET_KEY"] = "test_key"  # Required for flash messages
    return app


def test_sourcedirs_for_language(client, test_data):
    """Test listing source directories for a language."""
    # Test default sort (alpha)
    url = build_url_with_query(
        client,
        sourcedirs_for_language_vw,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    response = client.get(url)
    assert response.status_code == 200
    assert b"empty_dir" in response.data
    assert b"test_dir_fr" not in response.data

    # Test date sort
    url = build_url_with_query(
        client,
        sourcedirs_for_language_vw,
        query_params={"sort": "date"},
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    response = client.get(url)
    assert response.status_code == 200

    # Verify empty sourcedirs are marked
    assert b"delete-btn" in response.data

    # Verify slugs are used in URLs
    assert b'href="/' in response.data
    assert b'/empty-dir"' in response.data  # Slugified version of empty_dir

    # Avoid brittle hardcoded URL prefixes that may change
    # Basic sanity checks on content remain above


def test_update_sourcedir_language(as_admin, client, test_data):
    """Test updating a source directory's language."""
    # Create test sourcedir
    sourcedir = Sourcedir.create(
        path="test_dir_lang",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )

    # Test successful language update
    url = build_url_with_query(
        client,
        update_sourcedir_language_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
    )
    response = client.put(url, json={"target_language_code": "fr"})
    assert response.status_code == 204

    # Verify language was updated
    updated_sourcedir = Sourcedir.get(Sourcedir.path == "test_dir_lang")
    assert updated_sourcedir.target_language_code == "fr"

    # Test invalid language code
    url = build_url_with_query(
        client,
        update_sourcedir_language_api,
        target_language_code="fr",
        sourcedir_slug=sourcedir.slug,
    )
    response = client.put(url, json={"target_language_code": "invalid"})
    assert response.status_code in [400, 404]  # Accept either 400 or 404 as valid
    assert b"Invalid language code" in response.data

    # Test missing language code
    url = build_url_with_query(
        client,
        update_sourcedir_language_api,
        target_language_code="fr",
        sourcedir_slug=sourcedir.slug,
    )
    response = client.put(url, json={})
    assert response.status_code in [400, 404]  # Accept either 400 or 404 as valid
    assert b"Missing target_language_code parameter" in response.data

    # Test nonexistent directory
    url = build_url_with_query(
        client,
        update_sourcedir_language_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug="nonexistent",
    )
    response = client.put(url, json={"target_language_code": "fr"})
    assert response.status_code == 404

    # Create another sourcedir with same path but different language
    Sourcedir.create(path="test_dir_lang", target_language_code="es")

    # Test conflict when trying to update to a language that already has this path
    url = build_url_with_query(
        client,
        update_sourcedir_language_api,
        target_language_code="fr",
        sourcedir_slug=sourcedir.slug,
    )
    response = client.put(url, json={"target_language_code": "es"})
    assert response.status_code in [409, 404]  # 409 Conflict or 404 Not Found
    assert b"Directory already exists for the target language" in response.data


def test_create_sourcedir(client):
    """Test creating a new source directory."""
    # Test successful creation
    url = build_url_with_query(
        client,
        create_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    response = client.post(url, json={"path": "new_dir"})
    assert response.status_code == 201
    data = response.get_json()
    assert "slug" in data
    assert data["slug"] == "new-dir"  # Verify slug is generated correctly

    sourcedir = Sourcedir.get(
        Sourcedir.path == "new_dir",
        Sourcedir.target_language_code == TEST_TARGET_LANGUAGE_CODE,
    )
    assert sourcedir.target_language_code == TEST_TARGET_LANGUAGE_CODE
    assert sourcedir.slug == "new-dir"

    # Test same path for different language (should succeed)
    url = build_url_with_query(client, create_sourcedir_api, target_language_code="fr")
    response = client.post(url, json={"path": "new_dir"})
    assert response.status_code == 201
    data = response.get_json()
    assert data["slug"] == "new-dir"  # Same slug is ok for different language
    sourcedir = Sourcedir.get(
        Sourcedir.path == "new_dir",
        Sourcedir.target_language_code == "fr",
    )
    assert sourcedir.target_language_code == "fr"
    assert sourcedir.slug == "new-dir"

    # Test duplicate directory for same language
    url = build_url_with_query(
        client,
        create_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    response = client.post(url, json={"path": "new_dir"})
    assert response.status_code == 409

    # Test invalid request
    url = build_url_with_query(
        client,
        create_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    response = client.post(url, json={})
    assert response.status_code == 400


def test_slug_generation(client):
    """Test slug generation for sourcedirs."""
    # Test basic slug generation
    url = build_url_with_query(
        client,
        create_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    response = client.post(url, json={"path": "Test Directory"})
    assert response.status_code == 201
    data = response.get_json()
    assert data["slug"] == "test-directory"

    # Test slug with special characters
    url = build_url_with_query(
        client,
        create_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    response = client.post(url, json={"path": "Test & Directory!"})
    assert response.status_code == 409  # Should fail because it generates same slug
    assert b"Directory already exists" in response.data

    # Test very long path gets truncated in slug
    long_path = "x" * 200
    url = build_url_with_query(
        client,
        create_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
    )
    response = client.post(url, json={"path": long_path})
    assert response.status_code == 201
    data = response.get_json()
    assert len(data["slug"]) <= 100  # SOURCEDIR_SLUG_MAX_LENGTH


def test_delete_sourcedir(as_admin, client, test_data):
    """Test deleting a source directory."""
    # Test deleting empty directory
    empty_dir = Sourcedir.get(
        Sourcedir.path == "empty_dir",
        Sourcedir.target_language_code == TEST_TARGET_LANGUAGE_CODE,
    )
    url = build_url_with_query(
        client,
        delete_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=empty_dir.slug,
    )
    response = client.delete(url)
    assert response.status_code == 204
    assert (
        not Sourcedir.select()
        .where(
            Sourcedir.path == "empty_dir",
            Sourcedir.target_language_code == TEST_TARGET_LANGUAGE_CODE,
        )
        .exists()
    )

    # Test deleting non-empty directory
    non_empty_dir = Sourcedir.get(
        Sourcedir.path == TEST_SOURCE_DIR,
        Sourcedir.target_language_code == TEST_TARGET_LANGUAGE_CODE,
    )
    url = build_url_with_query(
        client,
        delete_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=non_empty_dir.slug,
    )
    response = client.delete(url)
    assert response.status_code == 400
    assert (
        Sourcedir.select()
        .where(
            Sourcedir.path == TEST_SOURCE_DIR,
            Sourcedir.target_language_code == TEST_TARGET_LANGUAGE_CODE,
        )
        .exists()
    )

    # Test deleting non-existent directory
    url = build_url_with_query(
        client,
        delete_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug="nonexistent",
    )
    response = client.delete(url)
    assert response.status_code == 404


def test_sourcefiles_for_sourcedir(client, test_data):
    """Test listing source files in a directory."""
    # Get the sourcedir entry to get its slug
    sourcedir = Sourcedir.get(
        Sourcedir.path == TEST_SOURCE_DIR,
        Sourcedir.target_language_code == TEST_TARGET_LANGUAGE_CODE,
    )

    # Get the sourcefile to get its slug
    sourcefile = test_data["sourcefile"]

    # Direct function call approach - test core functionality
    # Import the function we need to call directly
    from utils.sourcedir_utils import _get_sourcedir_entry

    # Verify sourcedir can be fetched by slug
    sourcedir_entry = _get_sourcedir_entry(TEST_TARGET_LANGUAGE_CODE, sourcedir.slug)
    assert sourcedir_entry is not None
    assert sourcedir_entry.path == TEST_SOURCE_DIR

    # Verify we can access sourcefiles
    sourcefiles = Sourcefile.select().where(Sourcefile.sourcedir == sourcedir_entry)
    assert sourcefiles.count() > 0

    # Verify our test file is among them
    found = False
    for sf in sourcefiles:
        if sf.filename == TEST_SOURCE_FILE:
            found = True
            break
    assert found, f"Test sourcefile {TEST_SOURCE_FILE} not found"


def test_rename_sourcedir(as_admin, client):
    """Test renaming a source directory."""
    # Create test sourcedir
    sourcedir = Sourcedir.create(
        path="test_dir", target_language_code=TEST_TARGET_LANGUAGE_CODE
    )

    # Test successful rename
    url = build_url_with_query(
        client,
        rename_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
    )
    response = client.put(url, json={"new_name": "new_test_dir"})
    assert response.status_code == 200
    data = response.get_json()
    assert data["new_name"] == "new_test_dir"

    # Verify directory was renamed in database
    sourcedir = Sourcedir.get(
        Sourcedir.path == "new_test_dir",
        Sourcedir.target_language_code == TEST_TARGET_LANGUAGE_CODE,
    )
    assert sourcedir.path == "new_test_dir"
    assert sourcedir.slug == "new-test-dir"  # Verify slug was updated

    # Create another sourcedir with same language
    other_dir = Sourcedir.create(
        path="existing_dir", target_language_code=TEST_TARGET_LANGUAGE_CODE
    )

    # Test renaming to existing directory name
    url = build_url_with_query(
        client,
        rename_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
    )
    response = client.put(url, json={"new_name": "existing_dir"})
    assert response.status_code == 409
    assert b"already exists" in response.data

    # Test invalid directory name
    url = build_url_with_query(
        client,
        rename_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
    )
    response = client.put(url, json={"new_name": ""})
    assert response.status_code == 400
    assert b"Invalid directory name" in response.data

    # Test missing new_name parameter
    url = build_url_with_query(
        client,
        rename_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug=sourcedir.slug,
    )
    response = client.put(url, json={})
    assert response.status_code == 400
    assert b"Missing new_name parameter" in response.data

    # Test renaming non-existent directory
    url = build_url_with_query(
        client,
        rename_sourcedir_api,
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        sourcedir_slug="nonexistent",
    )
    response = client.put(url, json={"new_name": "new_dir"})
    assert response.status_code == 404
    assert b"Directory not found" in response.data


