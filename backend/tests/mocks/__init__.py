"""Common test mocks for the application."""

from .search_mocks import mock_quick_search_for_wordform
from .audio_mocks import FakeElevenLabs, mock_openai_whisper
from .gpt_mocks import mock_gpt_from_template

__all__ = [
    "mock_quick_search_for_wordform",
    "FakeElevenLabs",
    "mock_openai_whisper",
    "mock_gpt_from_template",
]
