"""API endpoints for word forms.

All endpoints for interacting with word forms programmatically.
These endpoints follow the standard pattern:
/api/lang/word/...
"""

from flask import Blueprint, current_app, jsonify, request, send_from_directory
from peewee import DoesNotExist
import urllib.parse
from loguru import logger

from db_models import Wordform
from utils.word_utils import get_word_preview
from utils.lang_utils import get_language_name

# Import auth decorator
from utils.auth_utils import (
    api_auth_optional,
    api_auth_required,
    may_change,
    not_yours_response,
)

# Import exception
from utils.exceptions import AuthenticationRequiredForGenerationError
from utils.error_utils import safe_error_message
from utils.cache_utils import cache_publicly

# Create a blueprint with standardized prefix
wordform_api_bp = Blueprint("wordform_api", __name__, url_prefix="/api/lang/word")


@wordform_api_bp.route("/<target_language_code>/<word>/preview")
def word_preview_api(target_language_code: str, word: str):
    """Get preview data for word tooltips."""
    # Fix URL encoding issues with Vercel by explicitly unquoting the word parameter
    word = urllib.parse.unquote(word)

    preview = get_word_preview(target_language_code, word)
    if preview is None:
        response = jsonify(
            {"error": "Not Found", "description": f"Word '{word}' not found"}
        )
        response.status_code = 404
        return response
    # Pure DB read with no auth branch, so the hit is safe to share via the CDN
    return cache_publicly(jsonify(preview))


@wordform_api_bp.route("/<target_language_code>/<word>/mp3")
def get_mp3_api(target_language_code: str, word: str):
    """Return the MP3 file for the given word."""
    # Refuses a name that leads outside the folder, and gives a 404 if there is no file
    return send_from_directory(
        current_app.root_path, f"{word}.mp3", mimetype="audio/mpeg"
    )


@wordform_api_bp.route("/<target_language_code>/wordforms")
def wordforms_list_api(target_language_code: str):
    """Return all wordforms for a language.

    Returns a list of all wordforms for the specified language code.
    Each wordform includes basic metadata like wordform, translations, and part of speech.
    """
    # Get sort parameter from request
    sort_by = request.args.get("sort", "alpha")

    # Get all wordforms for this language
    wordforms = Wordform.get_all_wordforms_for(
        target_language_code=target_language_code, sort_by=sort_by
    )

    # Convert to list of dictionaries for JSON serialization
    wordforms_data = [wordform.to_dict() for wordform in wordforms]

    return cache_publicly(jsonify(wordforms_data))


@wordform_api_bp.route("/<target_language_code>/wordform/<wordform>")
@api_auth_optional  # Generation might be needed, so check auth
def get_wordform_metadata_api(target_language_code: str, wordform: str):
    """Get metadata for a wordform and its lemma.

    This API endpoint corresponds to the get_wordform_metadata_vw view function.
    It returns complete metadata for a wordform, including its lemma if available.
    If the wordform doesn't exist, it will search for possible matches.

    The find_or_create_wordform function now synchronously waits for wordform
    generation to complete, so this endpoint may take a few seconds to respond
    when a new wordform is being created.
    """
    # URL decode the wordform parameter to handle non-Latin characters properly
    decoded_wordform = urllib.parse.unquote(wordform)
    logger.info(
        f"[Flask API] Received request for wordform: '{decoded_wordform}' (raw: '{wordform}'), lang: '{target_language_code}'"
    )

    # Use the shared utility function to find or create the wordform
    from utils.word_utils import find_or_create_wordform

    logger.info(
        f"API request for wordform '{wordform}' in language '{target_language_code}'"
    )
    try:
        result = find_or_create_wordform(target_language_code, decoded_wordform)
        logger.info(
            f"[Flask API] find_or_create_wordform for '{decoded_wordform}' returned status: {result.get('status')}. Full result: {result}"
        )

        # Handle different status responses
        response_json = jsonify(result)
        status_code = 200

        if result.get("status") == "found":
            logger.info(
                f"[Flask API] Status 'found' for '{decoded_wordform}'. Sending {status_code}."
            )
            # find_or_create_wordform only reaches 'found' without generating when
            # the row already existed, and generation is unreachable anonymously
            # (it raises AuthenticationRequiredForGenerationError). cache_publicly
            # ignores authenticated requests, so this can only mark pre-existing
            # rows as cacheable.
            cache_publicly(response_json)
        elif result.get("status") == "multiple_matches":
            logger.info(
                f"[Flask API] Status 'multiple_matches' for '{decoded_wordform}'. Sending {status_code}."
            )
        elif result.get("status") == "redirect":
            logger.info(
                f"[Flask API] Status 'redirect' for '{decoded_wordform}'. Sending {status_code}."
            )
        elif result.get("status") == "invalid":
            status_code = 404
            logger.info(
                f"[Flask API] Status 'invalid' for '{decoded_wordform}'. Sending {status_code}."
            )
        else:
            logger.warning(
                f"[Flask API] Unknown status '{result.get('status')}' for '{decoded_wordform}'. Sending {status_code} by default. Result: {result}"
            )

        response_json.status_code = status_code
        logger.debug(
            f"[Flask API] About to send response for '{decoded_wordform}'. Status: {status_code}, Payload: {result}"
        )
        return response_json

    except AuthenticationRequiredForGenerationError as e:
        logger.warning(
            f"[Flask API] AuthenticationRequiredForGenerationError for '{decoded_wordform}': {e}"
        )
        error_data = {
            "error": "Authentication Required",
            "description": "Authentication required to search for or generate wordform details",
            "target_language_code": target_language_code,
            "target_language_name": get_language_name(target_language_code),
            "authentication_required_for_generation": True,  # Add a flag for frontend
            "wordform": decoded_wordform,  # Include the original wordform searched
        }
        return jsonify(error_data), 401
    except Exception as e:
        logger.exception(
            f"[Flask API] Unhandled exception for '{decoded_wordform}': {e}"
        )
        return (
            jsonify({"error": "Failed to process wordform", "description": safe_error_message(e, "process wordform")}),
            500,
        )


@wordform_api_bp.route(
    "/<target_language_code>/wordform/<wordform>/delete", methods=["POST"]
)
@api_auth_required
def delete_wordform_api(target_language_code: str, wordform: str):
    """Delete a wordform from the database."""
    # URL decode the wordform parameter to handle non-Latin characters properly
    # Defense in depth: decode explicitly here, in addition to middleware
    wordform = urllib.parse.unquote(wordform)

    try:
        wordform_model = Wordform.get(
            Wordform.wordform == wordform,
            Wordform.target_language_code == target_language_code,
        )
        if not may_change(wordform_model):
            return not_yours_response()
        wordform_model.delete_instance()
        # Return 204 No Content on successful deletion
        return "", 204
    except DoesNotExist:
        # Also return 204 if it doesn't exist, as the resource is effectively gone
        return "", 204
