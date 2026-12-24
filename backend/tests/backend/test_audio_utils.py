import httpx
import pytest
from loguru import logger

from config import MAX_AUDIO_SIZE_FOR_STORAGE
from tests.mocks.audio_mocks import (
    FAKE_MP3,
    mock_openai_whisper,
)  # noqa: F401 (a fixture)
from utils.audio_utils import (
    add_delays,
    ensure_audio_data,
    transcribe_audio,
    validate_audio_file,
)
from utils.exceptions import SpeechGenerationError


def test_validate_audio_file(tmp_path):
    """Test audio file validation."""
    # Test non-existent file
    non_existent = tmp_path / "nonexistent.mp3"
    is_valid, error = validate_audio_file(non_existent)
    assert not is_valid
    assert error == "File does not exist"

    # Test wrong extension
    wav_file = tmp_path / "test.wav"
    wav_file.write_bytes(b"fake wav data")
    is_valid, error = validate_audio_file(wav_file)
    assert not is_valid
    assert error == "Only MP3 files are supported"

    # Test empty file
    empty_mp3 = tmp_path / "empty.mp3"
    empty_mp3.write_bytes(b"")
    is_valid, error = validate_audio_file(empty_mp3)
    assert not is_valid
    assert error == "File is empty"

    # Test file too large
    large_mp3 = tmp_path / "large.mp3"
    large_mp3.write_bytes(b"x" * (MAX_AUDIO_SIZE_FOR_STORAGE + 1024))
    is_valid, error = validate_audio_file(large_mp3)
    assert not is_valid
    assert error is not None
    assert "MB" in error  # Check for size message

    # Test valid file
    valid_mp3 = tmp_path / "valid.mp3"
    valid_mp3.write_bytes(b"x" * 1024)  # 1KB file
    is_valid, error = validate_audio_file(valid_mp3)
    assert is_valid
    assert error is None


def test_add_delays():
    """Test adding delay markers to text."""
    # Test each case separately
    assert add_delays("one, two") == 'one, <break time="0.50s" />two'
    assert add_delays("one. two") == 'one. <break time="0.75s" />two'
    assert add_delays("line1\nline2") == 'line1\n<break time="1.00s" />line2'

    # Test a simple combined case - just ensure we get reasonable pauses
    result = add_delays("Hello, world.\nNew line")
    assert '<break time="0.50s" />' in result  # Has comma pause
    assert '<break time="1.00s" />' in result  # Has newline pause


def test_transcribe_audio(mock_openai_whisper, tmp_path):
    """Test audio transcription."""
    # Test with invalid language
    with pytest.raises(ValueError, match="Language xx not supported"):
        transcribe_audio(tmp_path / "test.mp3", "xx")

    # Create test audio file
    test_file = tmp_path / "test.mp3"
    test_file.write_bytes(b"fake mp3 data")

    # Test successful transcription
    text, metadata = transcribe_audio(test_file, "el")
    assert text == "Transcribed text"
    assert "model" in metadata
    assert metadata["model"] == "gpt-transcribe"
    # gpt-transcribe rejects or ignores whisper-1's other parameters
    sent = mock_openai_whisper.audio.transcriptions.create.call_args.kwargs
    assert set(sent) == {"model", "file", "languages"}
    assert sent["model"] == "gpt-transcribe"
    assert sent["languages"] == ["el"]

    # Test with file-like object
    with open(test_file, "rb") as f:
        text, metadata = transcribe_audio(f, "el")
        assert text == "Transcribed text"

    # "-" is how the app records "no text here". An empty text would be
    # transcribed again on every visit.
    mock_openai_whisper.audio.transcriptions.create.return_value.text = " "
    text, _ = transcribe_audio(test_file, "el")
    assert text == "-"


def test_ensure_audio_data(elevenlabs):
    assert ensure_audio_data("One, two", "es", should_add_delays=False) == FAKE_MP3
    assert (
        ensure_audio_data("One, two", "es", voice_settings={"stability": 0.9})
        == FAKE_MP3
    )

    plain, slow = elevenlabs.requests
    assert plain["text"] == "One, two"
    assert "voice_settings" not in plain
    assert "<break" in slow["text"]
    assert slow["voice_settings"]["stability"] == 0.9


def test_a_language_the_usual_model_garbles_uses_one_that_supports_it(elevenlabs):
    ensure_audio_data("một, hai", "vi")
    [request] = elevenlabs.requests
    assert request["model_id"] == "eleven_v4"
    assert request["language_code"] == "vi"
    assert request["text"] == "một, hai", "this model would misread <break>"


def test_recording_too_large_to_store_is_refused(elevenlabs, monkeypatch):
    monkeypatch.setattr("utils.audio_utils.MAX_AUDIO_SIZE_FOR_STORAGE", 3)
    logged = []
    handler = logger.add(logged.append, level="ERROR")
    try:
        with pytest.raises(SpeechGenerationError, match="too large"):
            ensure_audio_data("One", "el")
    finally:
        logger.remove(handler)
    assert "too large" in logged[0]


@pytest.mark.parametrize(
    "status_code, detail, about_the_voice",
    [
        (404, {"code": "voice_not_found"}, True),
        (403, {"code": "voice_access_denied"}, True),
        (400, {"status": "voice_not_found"}, True),  # the older form
        (400, {"code": "invalid_parameters", "param": "voice_id"}, True),
        (410, "Gone", True),
        (402, {"code": "insufficient_credits"}, False),
        (401, {"code": "unauthorized", "status": "quota_exceeded"}, False),
        (401, {"code": "unauthorized", "status": "invalid_api_key"}, False),
        (403, {"code": "insufficient_permissions"}, False),
        (429, {"code": "rate_limit_exceeded", "param": "voice_id"}, False),
        (400, {"code": "text_too_long", "param": "text"}, False),
        (500, None, False),
    ],
)
def test_whether_another_voice_might_work(
    elevenlabs, monkeypatch, status_code, detail, about_the_voice
):
    monkeypatch.setattr(
        elevenlabs,
        "_respond",
        lambda request: httpx.Response(status_code, json={"detail": detail}),
    )
    with pytest.raises(SpeechGenerationError) as error:
        ensure_audio_data("One", "el")
    assert error.value.about_the_voice is about_the_voice


def test_an_error_is_logged_by_its_more_specific_code(elevenlabs, monkeypatch):
    detail = {"code": "unauthorized", "status": "quota_exceeded"}
    monkeypatch.setattr(
        elevenlabs,
        "_respond",
        lambda request: httpx.Response(401, json={"detail": detail}),
    )
    with pytest.raises(SpeechGenerationError) as error:
        ensure_audio_data("One", "el")
    assert error.value.reason == "quota_exceeded"
