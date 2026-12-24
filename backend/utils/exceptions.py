class UserFacingError(Exception):
    """An error whose message was written for the user, so it is safe to show them.

    Raise it with text of our own, never with the text of another exception: log that
    instead. Handlers return `user_message`; for any other exception they use
    `error_utils.safe_error_message()`.
    """

    def __init__(self, user_message: str):
        super().__init__(user_message)
        self.user_message = user_message


class UserInputError(UserFacingError, ValueError):
    """The user gave us a value we can't accept."""


class SpeechGenerationError(UserFacingError):
    """ElevenLabs couldn't make a recording. `reason`, e.g. "insufficient_credits", is for the log.

    `about_the_voice` means that another voice might work.
    """

    def __init__(self, reason: str, about_the_voice: bool = False):
        super().__init__("New audio isn't available at the moment.")
        self.reason = reason
        self.about_the_voice = about_the_voice

    def __str__(self) -> str:
        return f"ElevenLabs couldn't make a recording: {self.reason}"


class AuthenticationRequiredForGenerationError(Exception):
    """Custom exception raised when AI generation is required but the user is not logged in."""

    pass


class DatabaseOverloadedError(Exception):
    """Raised when the connection pool is exhausted and we gave up waiting.

    Deliberately NOT a subclass of `playhouse.pool.MaxConnectionsExceeded`, which
    subclasses `ValueError`. Several handlers catch `ValueError` to turn bad input
    into a 400 (e.g. `sentence_api.ensure_sentence_audio_api`), so raw pool
    exhaustion was being reported to callers as "your request was malformed"
    instead of "the server is over capacity". Translating at the point we give up
    keeps overload distinguishable from user error everywhere downstream.
    """

    pass
