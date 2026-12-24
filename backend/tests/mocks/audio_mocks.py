"""Mocks for audio services."""

import json
from unittest.mock import Mock, patch

import httpx
import pytest
from elevenlabs.client import ElevenLabs

from config import ELEVENLABS_VOICE_POOL, ELEVENLABS_VOICES_BY_LANGUAGE

FAKE_MP3 = b"fake mp3 data"


class FakeElevenLabs:
    """Stands in for ElevenLabs' server, not for its SDK or our own code, so that a test fails if
    we call the SDK in a way that the installed version doesn't accept.
    """

    def __init__(self):
        self.requests: list[dict] = []
        self.audio = FAKE_MP3
        self.voices = {
            voice_id
            for voices in (
                ELEVENLABS_VOICE_POOL,
                *ELEVENLABS_VOICES_BY_LANGUAGE.values(),
            )
            for voice_id in voices.values()
        }
        # Refuse every request after this many
        self.credit: int | None = None

    def client(self) -> ElevenLabs:
        transport = httpx.MockTransport(self._respond)
        return ElevenLabs(
            api_key="test", httpx_client=httpx.Client(transport=transport)
        )

    def _respond(self, request: httpx.Request) -> httpx.Response:
        prefix, _, voice_id = request.url.path.rpartition("/")
        assert (request.method, prefix) == ("POST", "/v1/text-to-speech")
        self.requests.append({"voice_id": voice_id, **json.loads(request.content)})
        if voice_id not in self.voices:
            return self._refuse(404, "voice_not_found")
        if self.credit is not None and len(self.requests) > self.credit:
            return self._refuse(401, "quota_exceeded")
        return httpx.Response(200, content=self.audio)

    @staticmethod
    def _refuse(status_code: int, code: str) -> httpx.Response:
        detail = {"status": code, "message": "private {detail} of the account"}
        return httpx.Response(status_code, json={"detail": detail})


@pytest.fixture
def mock_openai_whisper():
    """Mock OpenAI Whisper API calls."""
    with patch("utils.audio_utils.client") as mock:
        mock_response = Mock()
        mock_response.text = "Transcribed text"
        mock.audio.transcriptions.create.return_value = mock_response
        yield mock
