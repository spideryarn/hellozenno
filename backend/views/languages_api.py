"""API endpoints for languages.

All endpoints for interacting with languages programmatically.
These endpoints follow the standard pattern:
/api/lang/...
"""

from flask import Blueprint, jsonify, request
import logging

from utils.lang_utils import get_all_languages, get_language_name
from utils.error_utils import safe_error_message
from utils.cache_utils import (
    cache_publicly,
    S_MAXAGE_LONG,
    STALE_WHILE_REVALIDATE_LONG,
)


logger = logging.getLogger(__name__)

languages_api_bp = Blueprint("languages_api", __name__, url_prefix="/api/lang")


@languages_api_bp.route("/languages", methods=["GET"])
def get_languages_api():
    """Get a list of all supported languages.

    Returns:
        JSON response with language data
    """
    languages = get_all_languages()
    # Static config, identical for every caller
    return cache_publicly(
        jsonify(languages), S_MAXAGE_LONG, STALE_WHILE_REVALIDATE_LONG
    )


@languages_api_bp.route("/language_name/<target_language_code>", methods=["GET"])
def get_language_name_api(target_language_code):
    """Get the display name for a language code.

    Args:
        target_language_code: 2-letter language code

    Returns:
        JSON response with the language name
    """
    try:
        name = get_language_name(target_language_code)
        return cache_publicly(
            jsonify({"code": target_language_code, "name": name}),
            S_MAXAGE_LONG,
            STALE_WHILE_REVALIDATE_LONG,
        )
    except LookupError as e:
        return jsonify({"error": safe_error_message(e, "get language name", "Unknown language code")}), 404
