"""Uploading files to a folder, through the API that the site uses."""

from io import BytesIO

import pytest
from PIL import Image

from config import MAX_IMAGE_SIZE_FOR_STORAGE, MAX_TEXT_SIZE_UPLOAD_ALLOWED
from db_models import Sourcedir, Sourcefile


@pytest.fixture
def upload(client):
    """Uploads (name, content) pairs together, and returns the response."""
    sourcedir = Sourcedir.create(path="Greek", target_language_code="el")

    def _upload(*files):
        return client.post(
            f"/api/lang/sourcedir/el/{sourcedir.slug}/upload",
            data={"files[]": [(BytesIO(content), name) for name, content in files]},
        )

    return _upload


def test_each_kind_of_file_is_stored_as_what_it_is(upload):
    noise = BytesIO()  # so that it compresses badly, and has to be shrunk
    Image.effect_noise((3000, 3000), 100).save(noise, "PNG")
    assert len(noise.getvalue()) > MAX_IMAGE_SIZE_FOR_STORAGE

    response = upload(
        ("page.png", noise.getvalue()),
        ("Song.MP3", b"sound"),
        ("story.TXT", "Για μένα----Καλημέρα".encode()),
        ("image.jpg", b"small enough to be kept as it is"),
    )
    assert response.status_code == 200
    assert response.get_json()["uploaded_count"] == 4

    page, song, story, renamed = Sourcefile.select().order_by(Sourcefile.id)
    assert page.sourcefile_type == "image"
    assert len(page.image_data) <= MAX_IMAGE_SIZE_FOR_STORAGE
    assert Image.open(BytesIO(page.image_data)).width < 3000
    assert (song.sourcefile_type, bytes(song.audio_data)) == ("audio", b"sound")
    assert (story.sourcefile_type, story.text_target) == ("text", "Καλημέρα")
    assert story.description == "Για μένα"
    # Phones call every photo image.jpg, so those get a name of their own
    assert renamed.filename.endswith("_Greek_el.jpg")


def test_a_file_that_is_already_there_is_kept(upload):
    upload(("a.txt", b"old"))
    response = upload(("a.txt", b"new"), ("b.txt", b"new"))

    counts = response.get_json()
    assert (counts["uploaded_count"], counts["skipped_count"]) == (1, 1)
    texts = {file.filename: file.text_target for file in Sourcefile.select()}
    assert texts == {"a.txt": "old", "b.txt": "new"}


def test_a_refused_file_says_why(upload):
    refused = [
        ("photo.heic", b"x"),
        ("long.TXT", b"x" * (MAX_TEXT_SIZE_UPLOAD_ALLOWED + 1)),
        ("latin.txt", "é".encode("latin-1")),
    ]
    response = upload(*refused)
    assert response.status_code == 400
    error = response.get_json()["error"]
    assert "photo.heic" in error and ".jpg" in error
    assert "long.TXT is too big (at most 1MB)" in error
    assert "latin.txt couldn't be read" in error

    # The others are still saved
    response = upload(("good.txt", b"text"), *refused)
    assert response.status_code == 200
    assert len(response.get_json()["errors"]) == 3
    assert [file.filename for file in Sourcefile.select()] == ["good.txt"]
