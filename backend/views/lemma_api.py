"""API endpoints for lemmas.

All endpoints for interacting with lemmas programmatically.
These endpoints follow the standard pattern:
/api/lang/lemma/...
"""

from flask import Blueprint, jsonify, request, send_file
import io
from peewee import DoesNotExist, fn, prefetch
import logging
import urllib.parse

from utils.lang_utils import get_language_name
from db_models import Lemma, UserLemma, LemmaAudio, Wordform, LemmaExampleSentence, Sentence
from utils.store_utils import load_or_generate_lemma_metadata
from utils.sourcefile_utils import complete_lemma_metadata
from utils.audio_utils import ensure_lemma_audio_variants

# Import the auth decorators and the new exception
from utils.auth_utils import (
    api_auth_optional,
    api_auth_required,
    may_change,
    not_yours_response,
)
from utils.exceptions import (
    AuthenticationRequiredForGenerationError,
    SpeechGenerationError,
    UserInputError,
)
from utils.error_utils import safe_error_message
from utils.cache_utils import (
    cache_publicly,
    S_MAXAGE_LONG,
    STALE_WHILE_REVALIDATE_LONG,
    S_MAXAGE_SHORT,
    STALE_WHILE_REVALIDATE_SHORT,
)

# Create a blueprint with standardized prefix
lemma_api_bp = Blueprint("lemma_api", __name__, url_prefix="/api/lang/lemma")

logger = logging.getLogger(__name__)


@lemma_api_bp.route("/<target_language_code>/<lemma>/data")
def get_lemma_data_api(target_language_code: str, lemma: str):
    """Get detailed data for a specific lemma."""
    try:
        lemma_model = Lemma.get(
            (Lemma.lemma == lemma)
            & (Lemma.target_language_code == target_language_code)
        )
        data = lemma_model.to_dict()
        return cache_publicly(jsonify(data))
    except DoesNotExist:
        response = jsonify(
            {"error": "Not Found", "description": f"Lemma '{lemma}' not found"}
        )
        response.status_code = 404
        return response


# -------------------------
# Lemma audio endpoints
# -------------------------


def _serialise_lemma_audio_variants(
    target_language_code: str, lemma: str, variants
) -> list[dict]:
    """Shape LemmaAudio rows for the API.

    Shared by the variants listing and the ensure endpoint so the two can never
    drift - the ensure response is what the client plays from, to avoid a
    read-after-write against a CDN-cached listing.
    """
    encoded_lemma = urllib.parse.quote(lemma, safe="")
    return [
        {
            "id": v.id,
            "provider": v.provider,
            "metadata": v.metadata or {},
            "created_at": (
                v.created_at.isoformat() if getattr(v, "created_at", None) else None
            ),
            "url": f"/api/lang/lemma/{target_language_code}/{encoded_lemma}/audio?variant_id={v.id}",
        }
        for v in variants
    ]


@lemma_api_bp.route("/<target_language_code>/<lemma>/audio/variants", methods=["GET"])
def get_lemma_audio_variants_api(target_language_code: str, lemma: str):
    """List available audio variants for a lemma by provider/voice.

    Public endpoint: returns empty list if none exist.
    """
    # Normalize lemma for consistent DB lookups (handle URL-encoded and Unicode forms)
    try:
        import urllib.parse
        import unicodedata

        lemma = urllib.parse.unquote(lemma)
        lemma = unicodedata.normalize("NFC", lemma)
    except Exception:
        pass
    try:
        lemma_model = Lemma.get(
            (Lemma.lemma == lemma)
            & (Lemma.target_language_code == target_language_code)
        )
    except DoesNotExist:
        return jsonify({"error": "Lemma not found"}), 404

    variants = (
        LemmaAudio.select()
        .where(LemmaAudio.lemma == lemma_model)
        .order_by(LemmaAudio.created_at)
    )
    out = _serialise_lemma_audio_variants(target_language_code, lemma, variants)
    # Short TTL: a logged-in user can add variants, and anonymous viewers
    # shouldn't lag far behind the real list.
    return cache_publicly(jsonify(out), S_MAXAGE_SHORT, STALE_WHILE_REVALIDATE_SHORT)


@lemma_api_bp.route("/<target_language_code>/<lemma>/audio", methods=["GET"])
def get_lemma_audio_stream_api(target_language_code: str, lemma: str):
    """Stream a random lemma audio variant."""
    # Normalize lemma for consistent DB lookups
    try:
        import urllib.parse
        import unicodedata

        lemma = urllib.parse.unquote(lemma)
        lemma = unicodedata.normalize("NFC", lemma)
    except Exception:
        pass
    try:
        lemma_model = Lemma.get(
            (Lemma.lemma == lemma)
            & (Lemma.target_language_code == target_language_code)
        )
    except DoesNotExist:
        return jsonify({"error": "Lemma not found"}), 404

    variant_id_param = request.args.get("variant_id")
    if variant_id_param:
        try:
            variant = LemmaAudio.get(
                (LemmaAudio.id == int(variant_id_param))
                & (LemmaAudio.lemma == lemma_model)
            )
        except (DoesNotExist, ValueError):
            return jsonify({"error": "Audio not found"}), 404
    else:
        variant = (
            LemmaAudio.select()
            .where(LemmaAudio.lemma == lemma_model)
            .order_by(fn.Random())
            .first()
        )
    if not variant:
        return jsonify({"error": "Audio not found"}), 404

    response = send_file(
        io.BytesIO(variant.audio_data), mimetype="audio/mpeg", as_attachment=False
    )
    metadata = variant.metadata or {}
    voice_name = metadata.get("voice_name")
    if voice_name:
        response.headers["X-Voice-Name"] = voice_name
    response.headers["X-Voice-Variant-Id"] = str(variant.id)
    response.headers["X-Audio-Provider"] = variant.provider
    if variant_id_param:
        # A specific variant's bytes never change. Without variant_id the response
        # is a random pick, so caching it would pin one variant for everyone.
        cache_publicly(response, S_MAXAGE_LONG, STALE_WHILE_REVALIDATE_LONG)
    return response


@lemma_api_bp.route("/<target_language_code>/<lemma>/audio/ensure", methods=["POST"])
@api_auth_required
def ensure_lemma_audio_api(target_language_code: str, lemma: str):
    """Ensure N distinct audio variants exist for a lemma.

    Query param: n (default 3). Uses global ELEVENLABS voice pool; disables delays.
    """
    try:
        from config import LEMMA_AUDIO_SAMPLES

        n = int(request.args.get("n", str(LEMMA_AUDIO_SAMPLES)))
    except Exception:
        from config import LEMMA_AUDIO_SAMPLES

        n = LEMMA_AUDIO_SAMPLES

    # Normalize lemma for consistent DB lookups
    try:
        import urllib.parse
        import unicodedata

        lemma = urllib.parse.unquote(lemma)
        lemma = unicodedata.normalize("NFC", lemma)
    except Exception:
        pass

    try:
        lemma_model = Lemma.get(
            (Lemma.lemma == lemma)
            & (Lemma.target_language_code == target_language_code)
        )
    except DoesNotExist:
        return jsonify({"error": "Lemma not found"}), 404

    try:
        variants, created = ensure_lemma_audio_variants(lemma_model, n=n)
    except AuthenticationRequiredForGenerationError:
        return (
            jsonify({"error": "Authentication required to generate audio"}),
            401,
        )
    except UserInputError as exc:
        return jsonify({"error": "Invalid request", "message": exc.user_message}), 400
    except SpeechGenerationError as exc:
        return (
            jsonify({"error": "Audio generation failed", "message": exc.user_message}),
            502,
        )
    except Exception as exc:
        logger.exception(f"Failed to ensure audio variants for lemma '{lemma}'")
        # Don't echo raw exception text: persistence failures now propagate here,
        # and their messages can carry schema and connection detail.
        return jsonify({"error": safe_error_message(exc, "ensure lemma audio")}), 500

    # Return the variants themselves so the client never has to re-read the
    # publicly-cacheable listing endpoint immediately after writing to it.
    return jsonify(
        {
            "created": created,
            "total": len(variants),
            "variants": _serialise_lemma_audio_variants(
                target_language_code, lemma, variants
            ),
        }
    )


@lemma_api_bp.route("/<target_language_code>/lemmas")
def lemmas_list_api(target_language_code: str):
    """Get all lemmas for a language.

    Returns a list of all lemmas for the specified language code.
    Supports sorting via the 'sort' query parameter:
    - 'alpha' (default): Sort alphabetically
    - 'date': Sort by last updated date
    - 'commonality': Sort by commonality score
    """
    # Get sort parameter from request
    sort = request.args.get("sort", "alpha")

    # Get all lemmas for this language from the database
    # Still using target_language_code as parameter for backward compatibility
    query = Lemma.get_all_lemmas_for(
        target_language_code=target_language_code, sort_by=sort
    )

    # Prefetch relationships to avoid N+1 queries when calling to_dict()
    lemmas = prefetch(query, Wordform, LemmaExampleSentence, Sentence)

    # Transform the response to match the frontend's expected format
    lemma_list = [lemma_obj.to_dict() for lemma_obj in lemmas]

    return cache_publicly(jsonify(lemma_list))


@lemma_api_bp.route("/<target_language_code>/lemma/<lemma>/metadata")
@api_auth_optional
def get_lemma_metadata_api(target_language_code: str, lemma: str):
    """Get detailed metadata for a lemma.

    This API endpoint corresponds to the get_lemma_metadata_vw view function.
    It returns complete metadata for a lemma, including default values for missing fields.

    If the lemma doesn't exist, it will be generated using Claude AI.
    """
    # URL decode the lemma parameter to handle non-Latin characters properly
    lemma = urllib.parse.unquote(lemma)

    try:
        # This will now potentially raise AuthenticationRequiredForGenerationError
        lemma_data = load_or_generate_lemma_metadata(
            lemma=lemma,
            target_language_code=target_language_code,
            generate_if_incomplete=True,
        )

        # Find the lemma model - it should exist now
        lemma_model = Lemma.get(
            Lemma.lemma == lemma,
            Lemma.target_language_code == target_language_code,
        )

        # All required fields should be handled by load_or_generate_lemma_metadata

        # Create the response
        response_data = {
            "lemma_metadata": lemma_data,
            "target_language_code": target_language_code,
            "target_language_name": get_language_name(target_language_code),
            "metadata": {
                "created_at": lemma_model.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                "updated_at": lemma_model.updated_at.strftime("%Y-%m-%d %H:%M:%S"),
            },
            "created_by_id": lemma_model.created_by_id,
        }
        # Anonymous callers can only reach here without generating: an incomplete
        # or missing lemma raises AuthenticationRequiredForGenerationError below,
        # and that 401 (with its partial metadata) is deliberately left uncached.
        return cache_publicly(jsonify(response_data))

    except AuthenticationRequiredForGenerationError:
        # Handle the case where generation requires login
        error_data = {
            "error": "Authentication Required",
            "description": "Authentication required to generate full lemma details",
            "target_language_code": target_language_code,
            "target_language_name": get_language_name(target_language_code),
            "authentication_required_for_generation": True,  # Add a flag for frontend
        }
        # Attempt to return partial data if lemma exists but is incomplete
        try:
            lemma_model = Lemma.get(
                Lemma.lemma == lemma,
                Lemma.target_language_code == target_language_code,
            )
            error_data["partial_lemma_metadata"] = lemma_model.to_dict()
            error_data["created_by_id"] = lemma_model.created_by_id
            error_data["metadata"] = {
                "created_at": lemma_model.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                "updated_at": lemma_model.updated_at.strftime("%Y-%m-%d %H:%M:%S"),
            }
        except DoesNotExist:
            # If lemma doesn't exist at all, just return the 401 error
            pass
        return jsonify(error_data), 401

    except DoesNotExist:
        # This case should theoretically not be hit anymore as load_or_generate
        # handles creation, but kept for safety.
        error_data = {
            "error": "Not Found",
            "description": f"Lemma '{lemma}' not found and could not be generated.",
            "target_language_code": target_language_code,
            "target_language_name": get_language_name(target_language_code),
        }
        response = jsonify(error_data)
        response.status_code = 404
        return response

    except Exception as e:
        # Handle other potential errors during generation/loading
        logger.exception(
            f"Error in get_lemma_metadata_api for lemma '{lemma}': {str(e)}"
        )
        error_data = {
            "error": "Failed to process lemma",
            "description": safe_error_message(e, f"get lemma metadata for '{lemma}'"),
            "target_language_code": target_language_code,
            "target_language_name": get_language_name(target_language_code),
        }
        response = jsonify(error_data)
        response.status_code = 500
        return response


@lemma_api_bp.route(
    "/<target_language_code>/<lemma>/complete_metadata", methods=["POST"]
)
@api_auth_required
def complete_lemma_metadata_api(target_language_code: str, lemma: str):
    """Complete the metadata for a specific lemma.

    This API endpoint processes an individual lemma to generate full metadata.
    It is designed to be called as part of the frontend-orchestrated processing queue.
    """
    # URL decode the lemma parameter to handle non-Latin characters properly
    lemma = urllib.parse.unquote(lemma)

    try:
        # Get the lemma model
        lemma_model = Lemma.get(
            (Lemma.lemma == lemma)
            & (Lemma.target_language_code == target_language_code)
        )

        # Complete the metadata
        lemma_model = complete_lemma_metadata(lemma_model)

        # Return the completed lemma data
        return jsonify(
            {
                "success": True,
                "lemma": lemma_model.to_dict(),
            }
        )

    except DoesNotExist:
        response = jsonify(
            {"error": "Not Found", "description": f"Lemma '{lemma}' not found"}
        )
        response.status_code = 404
        return response

    except Exception as e:
        response = jsonify(
            {"error": "Failed to complete lemma metadata", "description": safe_error_message(e, "complete lemma metadata")}
        )
        response.status_code = 500
        return response


@lemma_api_bp.route("/<target_language_code>/<lemma>/ignore", methods=["POST"])
@api_auth_required
def ignore_lemma_api(target_language_code: str, lemma: str):
    """Mark a lemma as ignored for the current user.

    This endpoint requires authentication and will add the lemma
    to the user's list of ignored lemmas.
    """
    # URL decode the lemma parameter to handle non-Latin characters properly
    lemma = urllib.parse.unquote(lemma)

    try:
        # Get the lemma model
        lemma_model = Lemma.get(
            (Lemma.lemma == lemma)
            & (Lemma.target_language_code == target_language_code)
        )

        # Get the user ID from Flask g object where api_auth_required stores it
        from flask import g

        user_id = g.user_id

        # Use the class method we defined in UserLemma
        user_lemma = UserLemma.ignore_lemma(user_id, lemma_model)

        return jsonify(
            {
                "success": True,
                "message": f"Lemma '{lemma}' ignored successfully",
                "ignored_dt": (
                    user_lemma.ignored_dt.isoformat() if user_lemma.ignored_dt else None  # type: ignore
                ),
            }
        )

    except DoesNotExist:
        response = jsonify(
            {"error": "Not Found", "description": f"Lemma '{lemma}' not found"}
        )
        response.status_code = 404
        return response

    except Exception as e:
        logger.exception(f"Error ignoring lemma '{lemma}': {str(e)}")
        response = jsonify({"error": "Failed to ignore lemma", "description": safe_error_message(e, "ignore lemma")})
        response.status_code = 500
        return response


@lemma_api_bp.route("/<target_language_code>/<lemma>/unignore", methods=["POST"])
@api_auth_required
def unignore_lemma_api(target_language_code: str, lemma: str):
    """Remove a lemma from the user's ignored list.

    This endpoint requires authentication and will remove the lemma
    from the user's list of ignored lemmas.
    """
    # URL decode the lemma parameter to handle non-Latin characters properly
    lemma = urllib.parse.unquote(lemma)

    try:
        # Get the lemma model
        lemma_model = Lemma.get(
            (Lemma.lemma == lemma)
            & (Lemma.target_language_code == target_language_code)
        )

        # Get the user ID from Flask g object where api_auth_required stores it
        from flask import g

        user_id = g.user_id

        # Use the class method we defined in UserLemma
        success = UserLemma.unignore_lemma(user_id, lemma_model)

        if success:
            return jsonify(
                {"success": True, "message": f"Lemma '{lemma}' unignored successfully"}
            )
        else:
            return jsonify(
                {"success": True, "message": f"Lemma '{lemma}' was not ignored"}
            )

    except DoesNotExist:
        response = jsonify(
            {"error": "Not Found", "description": f"Lemma '{lemma}' not found"}
        )
        response.status_code = 404
        return response

    except Exception as e:
        logger.exception(f"Error unignoring lemma '{lemma}': {str(e)}")
        response = jsonify({"error": "Failed to unignore lemma", "description": safe_error_message(e, "unignore lemma")})
        response.status_code = 500
        return response


@lemma_api_bp.route("/<target_language_code>/ignored")
@api_auth_required
def get_ignored_lemmas_api(target_language_code: str):
    """Get all lemmas that the current user has ignored.

    This endpoint requires authentication and returns the list of
    lemmas that the user has marked as ignored.
    """
    try:
        # Get the user ID from Flask g object where api_auth_required stores it
        from flask import g

        user_id = g.user_id

        # Get all ignored lemmas for this user and language
        ignored_lemmas = (
            UserLemma.select(UserLemma, Lemma)
            .join(Lemma)
            .where(
                (UserLemma.user_id == user_id)
                & (UserLemma.ignored_dt.is_null(False))
                & (Lemma.target_language_code == target_language_code)
            )
            .order_by(UserLemma.ignored_dt.desc())
        )

        # Build response
        result = []
        for ul in ignored_lemmas:
            result.append(
                {
                    "lemma": ul.lemma.lemma,
                    "target_language_code": ul.lemma.target_language_code,
                    "ignored_dt": ul.ignored_dt.isoformat() if ul.ignored_dt else None,
                    "translations": ul.lemma.translations,
                }
            )

        return jsonify(result)

    except Exception as e:
        logger.exception(f"Error getting ignored lemmas: {str(e)}")
        response = jsonify(
            {"error": "Failed to get ignored lemmas", "description": safe_error_message(e, "get ignored lemmas")}
        )
        response.status_code = 500
        return response


@lemma_api_bp.route("/<target_language_code>/lemma/<lemma>/delete", methods=["POST"])
@api_auth_required
def delete_lemma_api(target_language_code: str, lemma: str):
    """Delete a lemma and its word forms, if they can all be deleted by this person."""
    # URL decode the lemma parameter to handle non-Latin characters properly
    # Defense in depth: decode explicitly here, in addition to middleware
    lemma = urllib.parse.unquote(lemma)

    try:
        with Lemma._meta.database.atomic():  # type: ignore
            # Locked, so that nobody can add a word form while we're deleting
            lemma_model = (
                Lemma.select()
                .where(
                    Lemma.lemma == lemma,
                    Lemma.target_language_code == target_language_code,
                )
                .for_update()
                .get()
            )
            if not may_change(lemma_model):
                return not_yours_response()
            # Its word forms go too, so they have to be ours as well
            if not all(
                may_change(wordform)
                for wordform in Wordform.select(Wordform.created_by).where(
                    Wordform.lemma_entry == lemma_model
                )
            ):
                message = (
                    "Other people have added word forms to this, "
                    "so only an admin can delete it."
                )
                return (
                    jsonify(
                        {"error": "Forbidden", "reason": "has_others", "message": message}
                    ),
                    403,
                )
            lemma_model.delete_instance()
        # Return 204 No Content on successful deletion
        return "", 204
    except DoesNotExist:
        # Also return 204 if it doesn't exist, as the resource is effectively gone
        return "", 204
