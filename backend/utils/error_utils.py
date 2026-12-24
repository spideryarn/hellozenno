"""Error handling utilities for safe error responses."""

from anthropic import APIConnectionError, APIStatusError
from flask import jsonify, make_response, request
from loguru import logger
from playhouse.pool import MaxConnectionsExceeded
from utils.exceptions import DatabaseOverloadedError, UserFacingError


GENERIC_ERROR_MESSAGE = "An internal error occurred. Please try again later."


def safe_error_message(
    error: Exception, context: str = "", user_message: str = GENERIC_ERROR_MESSAGE
) -> str:
    """Log an unexpected error in full, and return a message that is safe to send.

    The message is the same in development: the detail is in logs/backend.log. Pass
    `user_message`, in words of our own, where we can tell the user what to do.
    """
    logger.exception(f"{context}: {error}" if context else str(error))
    return user_message


def generation_error_message(error: Exception, context: str) -> str:
    """Like safe_error_message(), but says why the AI service failed, where we know."""
    message = GENERIC_ERROR_MESSAGE
    if isinstance(error, UserFacingError):
        message = error.user_message
    elif isinstance(error, APIConnectionError) or (
        isinstance(error, APIStatusError)
        and (error.status_code == 429 or error.status_code >= 500)
    ):
        message = "The AI service is busy or can't be reached. Please try again in a few minutes."
    return safe_error_message(error, context, message)


# How long to tell a caller to wait out a pool-exhaustion burst. Matches the pool's
# own connect timeout (config.DB_POOL_CONFIG["timeout"]): by the time we have given
# up waiting, another few seconds is the right order of magnitude to retry in.
POOL_EXHAUSTION_RETRY_AFTER = 5


def register_pool_exhaustion_handler(app):
    """Report connection-pool exhaustion as 503, not 500.

    This is transient overload, not a bug: the pool is capped per function instance,
    so a burst of concurrent anonymous reads can starve an otherwise valid request -
    including a logged-in user's write. Returning 500 made every such failure look
    like a crash and told the caller nothing useful; 503 + Retry-After says "come
    back", which is what a well-behaved client or crawler needs to hear to stop
    retrying immediately and deepening the pile-up.

    Registered as a function so tests can apply it to a bare app - the test client
    builds its own Flask app rather than going through create_app().
    """

    @app.errorhandler(DatabaseOverloadedError)
    @app.errorhandler(MaxConnectionsExceeded)
    def _pool_exhausted(e):
        logger.warning(f"Connection pool exhausted for {request.path}")
        if request.path.startswith("/api/"):
            response = jsonify(
                {
                    "error": "Service temporarily unavailable",
                    "status_code": 503,
                    "message": "The server is briefly over capacity. Please retry.",
                }
            )
        else:
            response = make_response("Service Temporarily Unavailable")
        response.status_code = 503
        response.headers["Retry-After"] = str(POOL_EXHAUSTION_RETRY_AFTER)
        return response

    return app


def register_server_error_handler(app):
    """Log an unhandled exception in full, and answer with a plain 500."""

    @app.errorhandler(500)
    def _server_error(e):
        original_error = getattr(e, "original_exception", None) or e
        logger.opt(exception=original_error).error(
            f"Unhandled exception for {request.method} {request.path}: {original_error}"
        )
        if request.path.startswith("/api/"):
            return (
                jsonify(
                    {
                        "error": "Internal server error",
                        "status_code": 500,
                        "message": GENERIC_ERROR_MESSAGE,
                    }
                ),
                500,
            )
        return "Internal Server Error", 500

    return app
