"""Checks every voice and language we use against the real ElevenLabs. Costs about 100 characters of credit.

Skipped unless ELEVENLABS_LIVE_API_KEY is set: see docs/reference/AUDIO.md. It is a separate variable
because .env.testing overrides ELEVENLABS_API_KEY.
"""

import os

import pytest
from elevenlabs.client import ElevenLabs

from config import ELEVENLABS_VOICE_POOL, SUPPORTED_LANGUAGES
from utils.audio_utils import ensure_audio_data, speech_model

LIVE_API_KEY = os.environ.get("ELEVENLABS_LIVE_API_KEY", "").strip()


pytestmark = [
    pytest.mark.uses_network,
    pytest.mark.skipif(not LIVE_API_KEY, reason="Set ELEVENLABS_LIVE_API_KEY to run"),
]


@pytest.mark.parametrize("voice_name", ELEVENLABS_VOICE_POOL)
def test_voice_works(voice_name, monkeypatch):
    monkeypatch.setattr(
        "utils.audio_utils._elevenlabs_client",
        lambda: ElevenLabs(api_key=LIVE_API_KEY, timeout=30),
    )
    audio = ensure_audio_data(
        "γεια", "el", voice_name=voice_name, voice_settings={"stability": 0.92}
    )
    assert audio.startswith((b"ID3", b"\xff\xfb"))
    assert len(audio) > 5000


def test_every_language_is_supported_by_its_model():
    """ElevenLabs gives no error for a language that a model doesn't support: it garbles it."""
    models = {
        model.model_id: {language.language_id for language in model.languages or []}
        for model in ElevenLabs(api_key=LIVE_API_KEY).models.list()
        if model.can_do_text_to_speech
    }
    unsupported = {
        language
        for language in SUPPORTED_LANGUAGES
        # They call Tagalog Filipino
        if {"tl": "fil"}.get(language, language) not in models[speech_model(language)]
    }
    assert not unsupported
