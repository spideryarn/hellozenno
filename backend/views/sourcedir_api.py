"""API endpoints for source directories.

All endpoints for interacting with source directories programmatically.
These endpoints follow the standard pattern:
/api/lang/sourcedir/<target_language_code>/...
"""

import datetime
from pathlib import Path

from flask import Blueprint, jsonify, request, url_for
from peewee import DoesNotExist
from slugify import slugify

from config import (
    AUDIO_SOURCE_EXTENSIONS,
    MAX_AUDIO_SIZE_UPLOAD_ALLOWED,
    MAX_IMAGE_SIZE_UPLOAD_ALLOWED,
    MAX_TEXT_SIZE_UPLOAD_ALLOWED,
    MAX_NUMBER_UPLOAD_FILES,
    SOURCE_EXTENSIONS,
    TEXT_SOURCE_EXTENSIONS,
)
from db_models import Sentence, Sourcedir, Sourcefile
from utils.lang_utils import VALID_target_language_codeS
from utils.sourcedir_utils import (
    add_sourcefile,
    _get_sourcedir_entry,
    allowed_file,
    get_sourcedirs_for_language,
    get_sourcefiles_for_sourcedir,
)
from loguru import logger
from utils.sourcefile_utils import process_uploaded_file
from utils.auth_utils import api_auth_required, may_change, not_yours_response
from utils.error_utils import safe_error_message
from utils.cache_utils import cache_publicly

# Create a blueprint with standardized prefix
sourcedir_api_bp = Blueprint(
    "sourcedir_api", __name__, url_prefix="/api/lang/sourcedir"
)


@sourcedir_api_bp.route("/<target_language_code>", methods=["POST"])
@api_auth_required
def create_sourcedir_api(target_language_code: str):
    """Create a new source directory."""
    data = request.get_json()
    if not data or "path" not in data:
        return jsonify({"error": "Missing path parameter"}), 400

    path = data["path"].strip()
    if not path:
        return jsonify({"error": "Path cannot be empty"}), 400
    if not slugify(path):
        return (
            jsonify({"error": "The name needs at least one letter or number"}),
            400,
        )

    # Check if sourcedir already exists for this language
    if (
        Sourcedir.select()
        .where(
            Sourcedir.path == path,
            Sourcedir.target_language_code == target_language_code,
        )
        .exists()
    ):
        return jsonify({"error": "Directory already exists"}), 409

    # Check if a sourcedir with the same slug exists for this language
    test_slug = slugify(str(path))[:100]
    if (
        Sourcedir.select()
        .where(
            Sourcedir.slug == test_slug,
            Sourcedir.target_language_code == target_language_code,
        )
        .exists()
    ):
        return jsonify({"error": "Directory already exists"}), 409

    try:
        # Create new sourcedir with language code
        sourcedir = Sourcedir.create(
            path=path,
            target_language_code=target_language_code,
            slug=test_slug,
            created_at=datetime.datetime.now(),
            updated_at=datetime.datetime.now(),
        )
        return (
            jsonify(
                {"id": sourcedir.id, "path": sourcedir.path, "slug": sourcedir.slug}
            ),
            201,
        )
    except Exception as e:
        return jsonify({"error": safe_error_message(e, "create sourcedir")}), 500


@sourcedir_api_bp.route("/<target_language_code>/<sourcedir_slug>", methods=["DELETE"])
@api_auth_required
def delete_sourcedir_api(target_language_code: str, sourcedir_slug: str):
    """Delete a source directory if it's empty."""
    try:
        with Sourcedir._meta.database.atomic():  # type: ignore
            # Locked, so that nobody can add a file between the check and the delete
            sourcedir_entry = (
                Sourcedir.select()
                .where(
                    Sourcedir.slug == sourcedir_slug,
                    Sourcedir.target_language_code == target_language_code,
                )
                .for_update()
                .get()
            )
            if not may_change(sourcedir_entry):
                return not_yours_response()

            # Check if the sourcedir has any sourcefiles
            if (
                Sourcefile.select()
                .where(Sourcefile.sourcedir == sourcedir_entry)
                .exists()
            ):
                message = "Cannot delete directory that contains files"
                return jsonify({"error": message, "message": message}), 400

            Sentence.release_from(sourcedir_entry)
            # Delete the sourcedir
            sourcedir_entry.delete_instance()
        return "", 204

    except DoesNotExist:
        return jsonify({"error": "Directory not found"}), 404
    except Exception as e:
        return jsonify({"error": safe_error_message(e, "delete sourcedir")}), 500


@sourcedir_api_bp.route(
    "/<target_language_code>/<sourcedir_slug>/language", methods=["PUT"]
)
@api_auth_required
def update_sourcedir_language_api(target_language_code: str, sourcedir_slug: str):
    """Update the language of a source directory."""
    try:
        data = request.get_json()
        if not data or "target_language_code" not in data:
            return (
                jsonify({"error": "Missing target_language_code parameter"}),
                400,
            )

        new_target_language_code = data["target_language_code"]

        # Validate the new language code
        if not new_target_language_code in VALID_target_language_codeS:
            return jsonify({"error": "Invalid language code"}), 400

        with Sourcedir._meta.database.atomic():  # type: ignore
            # Locked, so that nobody can add a file between the check and the change
            sourcedir_entry = (
                Sourcedir.select()
                .where(
                    Sourcedir.slug == sourcedir_slug,
                    Sourcedir.target_language_code == target_language_code,
                )
                .for_update()
                .get()
            )

            if not may_change(sourcedir_entry):
                return not_yours_response()

            # Its files go to the new language too, so they have to be ours as well
            if not all(
                may_change(sourcefile)
                for sourcefile in Sourcefile.select(Sourcefile.created_by).where(
                    Sourcefile.sourcedir == sourcedir_entry
                )
            ):
                return not_yours_response(
                    "Other people have added files to this, "
                    "so only an admin can change its language."
                )

            # Check if a sourcedir with the same path already exists for the new language
            if (
                Sourcedir.select()
                .where(
                    Sourcedir.path == sourcedir_entry.path,
                    Sourcedir.target_language_code == new_target_language_code,
                    Sourcedir.id != sourcedir_entry.id,  # type: ignore
                )
                .exists()
            ):
                return (
                    jsonify({"error": "Directory already exists for the target language"}),
                    409,
                )

            # Update the language code
            sourcedir_entry.target_language_code = new_target_language_code
            sourcedir_entry.save(only=["target_language_code", "updated_at"])

        return "", 204

    except DoesNotExist:
        return jsonify({"error": "Directory not found"}), 404
    except Exception as e:
        return jsonify({"error": safe_error_message(e, "update sourcedir language")}), 500


@sourcedir_api_bp.route(
    "/<target_language_code>/<sourcedir_slug>/rename", methods=["PUT"]
)
@api_auth_required
def rename_sourcedir_api(target_language_code: str, sourcedir_slug: str):
    """Rename a source directory."""
    try:
        data = request.get_json()
        if not data or "new_name" not in data:
            return jsonify({"error": "Missing new_name parameter"}), 400

        new_name = data["new_name"].strip()
        if not new_name:
            return jsonify({"error": "Invalid directory name"}), 400
        if not slugify(new_name):
            return (
                jsonify({"error": "The name needs at least one letter or number"}),
                400,
            )

        # Get the sourcedir entry
        sourcedir_entry = Sourcedir.get(
            Sourcedir.slug == sourcedir_slug,
            Sourcedir.target_language_code == target_language_code,
        )

        if not may_change(sourcedir_entry):
            return not_yours_response()

        # Check if a sourcedir with the new name already exists for this language
        if (
            Sourcedir.select()
            .where(
                Sourcedir.path == new_name,
                Sourcedir.target_language_code == target_language_code,
                Sourcedir.id != sourcedir_entry.id,  # type: ignore
            )
            .exists()
        ):
            return jsonify({"error": "A directory with this name already exists"}), 409

        # Update both path and slug
        sourcedir_entry.path = new_name
        sourcedir_entry.slug = slugify(new_name)
        sourcedir_entry.save(only=["path", "slug", "updated_at"])

        return jsonify({"new_name": new_name, "slug": sourcedir_entry.slug}), 200

    except DoesNotExist:
        return jsonify({"error": "Directory not found"}), 404
    except Exception as e:
        return jsonify({"error": safe_error_message(e, "rename sourcedir")}), 500


@sourcedir_api_bp.route(
    "/<target_language_code>/<sourcedir_slug>/upload", methods=["POST"]
)
@api_auth_required
def upload_sourcedir_new_sourcefile_api(target_language_code: str, sourcedir_slug: str):
    """Handle file upload to a source directory."""
    try:
        # Get the sourcedir entry by slug
        sourcedir_entry = _get_sourcedir_entry(target_language_code, sourcedir_slug)

        # Check if files were uploaded
        if "files[]" not in request.files:
            return jsonify({"error": "No files selected"}), 400

        files = request.files.getlist("files[]")

        # Check number of files
        if len(files) > MAX_NUMBER_UPLOAD_FILES:
            return (
                jsonify(
                    {
                        "error": f"Too many files. Maximum {MAX_NUMBER_UPLOAD_FILES} files allowed"
                    }
                ),
                400,
            )

        # Get sourcedir using helper
        sourcedir_entry = _get_sourcedir_entry(target_language_code, sourcedir_slug)

        uploaded_count = 0
        skipped_count = 0
        errors = []  # why each refused file was refused, in words for the reader
        for file in files:
            if file.filename == "" or not file.filename:
                continue

            # Validate file
            if not allowed_file(file.filename):
                errors.append(
                    f"We can't read {file.filename}. "
                    f"Supported formats: {', '.join(sorted(SOURCE_EXTENSIONS))}"
                )
                continue

            # Read file content
            file_content = file.read()

            # Check file size against upload limit
            ext = Path(file.filename).suffix.lower()
            if ext in AUDIO_SOURCE_EXTENSIONS:
                size_limit = MAX_AUDIO_SIZE_UPLOAD_ALLOWED
            elif ext in TEXT_SOURCE_EXTENSIONS:
                size_limit = MAX_TEXT_SIZE_UPLOAD_ALLOWED
            else:
                size_limit = MAX_IMAGE_SIZE_UPLOAD_ALLOWED

            if len(file_content) > size_limit:
                errors.append(
                    f"{file.filename} is too big (at most {size_limit // (1024*1024)}MB)"
                )
                continue

            try:
                # Process the uploaded file
                print(f"\nDEBUG: Processing file {file.filename}")
                file_content, filename, metadata = process_uploaded_file(
                    file_content,
                    file.filename,
                    str(sourcedir_entry.path),
                    target_language_code,
                )
                print(f"DEBUG: Generated filename: {filename}")

                # Check if file already exists
                if (
                    Sourcefile.select()
                    .where(
                        (Sourcefile.sourcedir == sourcedir_entry)
                        & (Sourcefile.filename == filename)
                    )
                    .exists()
                ):
                    print(f"DEBUG: File {filename} already exists, skipping")
                    skipped_count += 1
                    continue

                # Create sourcefile entry without processing
                print(f"DEBUG: Creating sourcefile with filename {filename}")

                # Determine file type and set appropriate fields
                # Initialize description variable for all file types
                description = None
                if "description" in metadata and metadata["description"] is not None:
                    description = metadata["description"]

                if ext in AUDIO_SOURCE_EXTENSIONS:
                    sourcefile_type = "audio"
                    image_data = None
                    audio_data = file_content
                    text_target = ""  # Will be populated during processing
                elif ext in TEXT_SOURCE_EXTENSIONS:
                    sourcefile_type = "text"
                    image_data = None
                    audio_data = None
                    # For text files, we use the file content directly as text_target
                    text_target = file_content.decode("utf-8").strip()
                else:
                    sourcefile_type = "image"
                    image_data = file_content
                    audio_data = None
                    text_target = ""  # Will be populated during processing

                sourcefile = add_sourcefile(
                    sourcedir_entry,
                    filename=filename,
                    image_data=image_data,
                    audio_data=audio_data,
                    text_target=text_target,
                    text_english="",  # Will be populated during processing
                    metadata=metadata,
                    sourcefile_type=sourcefile_type,
                    description=description,
                )
                print(f"DEBUG: Created sourcefile with ID {sourcefile.id}")
                uploaded_count += 1

            except ValueError as e:
                print(f"Upload validation error: {str(e)}")
                errors.append(f"{file.filename} couldn't be read")
                continue

        # Return JSON response with appropriate status code
        response_data = {
            "uploaded_count": uploaded_count,
            "skipped_count": skipped_count,
            "errors": errors,
        }

        # Use HTTP 200 if files were uploaded, 204 if only skipped files,
        # or 400 if no valid files were uploaded
        if uploaded_count > 0:
            return jsonify(response_data), 200
        elif skipped_count > 0:
            return jsonify(response_data), 200
        else:
            error = ". ".join(errors) or "No valid files were uploaded"
            return jsonify({"error": error}), 400

    except DoesNotExist:
        return jsonify({"error": "Source directory not found"}), 404
    except Exception as e:
        print(f"DEBUG: Upload failed: {str(e)}")
        return jsonify({"error": safe_error_message(e, "upload sourcefile")}), 500


@sourcedir_api_bp.route(
    "/<target_language_code>/<sourcedir_slug>/update_description",
    methods=["PUT"],
)
@api_auth_required
def update_sourcedir_description_api(target_language_code: str, sourcedir_slug: str):
    """Update the description of a sourcedir."""
    try:
        # Get the data from the request
        data = request.get_json()
        if not data or "description" not in data:
            return jsonify({"error": "Missing description parameter"}), 400

        description = data["description"]

        # Get the sourcedir entry
        sourcedir_entry = Sourcedir.get(
            Sourcedir.slug == sourcedir_slug,
            Sourcedir.target_language_code == target_language_code,
        )

        # Update the description
        sourcedir_entry.description = description
        sourcedir_entry.save(only=["description", "updated_at"])

        return "", 204  # No content response on success

    except DoesNotExist:
        return jsonify({"error": "Sourcedir not found"}), 404
    except Exception as e:
        return jsonify({"error": safe_error_message(e, "update sourcedir description")}), 500


@sourcedir_api_bp.route("/<target_language_code>/sources", methods=["GET"])
def get_sourcedirs_for_language_api(target_language_code: str):
    """Get all source directories for a specific language.

    Returns a JSON response with the sourcedirs and related statistics.
    """
    # Get sort parameter from query string (default to 'alpha')
    sort_by = request.args.get("sort", "date")

    try:
        # Use the utility function to get all data
        result = get_sourcedirs_for_language(target_language_code, sort_by)

        # Format the response for the API
        response = {
            "target_language_code": result["target_language_code"],
            "language_name": result["target_language_name"],
            "sources": [],
        }

        # Format sources in the expected structure for SvelteKit
        for sourcedir in result["sourcedirs"]:
            stats = result["sourcedir_stats"].get(sourcedir["slug"], {})
            source = {
                "name": sourcedir["path"],
                "display_name": sourcedir["path"],
                "slug": sourcedir["slug"],
                "description": sourcedir.get("description", ""),
                "created_at": (
                    sourcedir.get("created_at").isoformat()
                    if sourcedir.get("created_at")
                    else None
                ),
                "updated_at": (
                    sourcedir.get("updated_at").isoformat()
                    if sourcedir.get("updated_at")
                    else None
                ),
                "statistics": {
                    "file_count": stats.get("file_count", 0),
                    "sentence_count": stats.get("phrase_count", 0),
                },
                "is_empty": sourcedir["slug"] in result["empty_sourcedirs"],
            }
            response["sources"].append(source)

        # Pure DB read with no auth branch, so an anonymous 200 is safe to
        # share via the CDN. Logged-in users who create/rename/delete
        # sourcedirs send their access token, which keeps them off this cache.
        return cache_publicly(jsonify(response))

    except Exception as e:
        logger.error(f"Error getting sourcedirs: {str(e)}")
        return jsonify({"error": safe_error_message(e, "get sourcedirs")}), 500


@sourcedir_api_bp.route("/<target_language_code>/<sourcedir_slug>", methods=["GET"])
def sourcefiles_for_sourcedir_api(target_language_code: str, sourcedir_slug: str):
    """
    Get all source files in a directory.

    Returns a JSON response with the sourcedir info and its sourcefiles.
    """
    try:
        # Use the utility function to get all data
        result = get_sourcefiles_for_sourcedir(target_language_code, sourcedir_slug)

        # Format the response for the API
        sourcedir_entry = result["sourcedir"]
        response = {
            "success": True,
            "sourcedir": {
                "id": sourcedir_entry.id,
                "path": sourcedir_entry.path,
                "slug": sourcedir_entry.slug,
                "description": sourcedir_entry.description,
                "target_language_code": sourcedir_entry.target_language_code,
                "created_by_id": sourcedir_entry.created_by_id,
                "created_at": (
                    sourcedir_entry.created_at.isoformat()
                    if sourcedir_entry.created_at
                    else None
                ),
                "updated_at": (
                    sourcedir_entry.updated_at.isoformat()
                    if sourcedir_entry.updated_at
                    else None
                ),
            },
            "sourcefiles": result["sourcefiles"],
            "language_name": result["target_language_name"],
            "has_vocabulary": result["has_vocabulary"],
            "supported_languages": result["supported_languages"],
        }

        # Pure DB read with no auth branch. Logged-in users who create/move/
        # rename/delete sourcefiles forward their access token from the SSR
        # loader, which keeps them off this cache.
        return cache_publicly(jsonify(response))

    except DoesNotExist:
        return jsonify({"success": False, "error": "Source directory not found"}), 404
    except Exception as e:
        logger.error(f"Error retrieving sourcefiles: {str(e)}")
        return jsonify({"success": False, "error": safe_error_message(e, "get sourcefiles")}), 500
