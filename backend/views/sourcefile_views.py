"""The files that people uploaded, for the frontend to show, play or download.

The pages themselves are in the frontend, at the same kind of address.
"""

import unicodedata
from io import BytesIO
from pathlib import Path

from flask import Blueprint, abort, send_file
from peewee import DoesNotExist

from utils.sourcefile_utils import _get_sourcefile_entry

sourcefile_views_bp = Blueprint("sourcefile_views", __name__, url_prefix="/language")

MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".mp3": "audio/mpeg",
}


def _get_sourcefile_with_content(
    target_language_code: str, sourcedir_slug: str, sourcefile_slug: str
):
    try:
        return _get_sourcefile_entry(
            target_language_code, sourcedir_slug, sourcefile_slug, include_blobs=True
        )
    except DoesNotExist:
        abort(404, description="File not found")


def _header_safe(filename: str) -> str:
    """Without line breaks and the like, which a header can't hold."""
    return "".join(" " if unicodedata.category(c) == "Cc" else c for c in filename)


def access_sourcefile(
    target_language_code: str,
    sourcedir_slug: str,
    sourcefile_slug: str,
    *,
    as_attachment: bool = False,
):
    """Send the uploaded file, whatever its type."""
    sourcefile_entry = _get_sourcefile_with_content(
        target_language_code, sourcedir_slug, sourcefile_slug
    )
    if sourcefile_entry.sourcefile_type in ["audio", "youtube_audio"]:
        content = sourcefile_entry.audio_data
    else:
        content = sourcefile_entry.image_data
    if content is None:
        abort(404, description="This file has no content to show")

    filename = str(sourcefile_entry.filename)
    return send_file(
        BytesIO(content),
        mimetype=MIME_TYPES.get(
            Path(filename).suffix.lower(), "application/octet-stream"
        ),
        as_attachment=as_attachment,
        download_name=_header_safe(filename),
    )


@sourcefile_views_bp.route(
    "/<target_language_code>/source/<sourcedir_slug>/<sourcefile_slug>/view"
)
def view_sourcefile_vw(
    target_language_code: str, sourcedir_slug: str, sourcefile_slug: str
):
    """View the source file."""
    return access_sourcefile(target_language_code, sourcedir_slug, sourcefile_slug)


@sourcefile_views_bp.route(
    "/<target_language_code>/source/<sourcedir_slug>/<sourcefile_slug>/download"
)
def download_sourcefile_vw(
    target_language_code: str, sourcedir_slug: str, sourcefile_slug: str
):
    """Download the source file."""
    return access_sourcefile(
        target_language_code, sourcedir_slug, sourcefile_slug, as_attachment=True
    )


@sourcefile_views_bp.route(
    "/<target_language_code>/source/<sourcedir_slug>/<sourcefile_slug>/audio"
)
def play_sourcefile_audio_vw(
    target_language_code: str, sourcedir_slug: str, sourcefile_slug: str
):
    """Play the audio of a source file, which a text file can have too."""
    sourcefile_entry = _get_sourcefile_with_content(
        target_language_code, sourcedir_slug, sourcefile_slug
    )
    if sourcefile_entry.audio_data is None:
        abort(404, description="Audio content not found")
    return send_file(
        BytesIO(sourcefile_entry.audio_data),
        mimetype="audio/mpeg",
        download_name=_header_safe(
            Path(str(sourcefile_entry.filename)).with_suffix(".mp3").name
        ),
    )
