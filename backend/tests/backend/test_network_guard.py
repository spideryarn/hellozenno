"""The guard in tests/network_guard.py notices a request even when the error is swallowed."""

import anthropic
import pytest
import requests

from tests.network_guard import take_attempts


def test_a_swallowed_request_is_still_noticed():
    with pytest.raises(requests.ConnectionError):
        requests.get("https://api.elevenlabs.io/v1/voices", timeout=5)
    with pytest.raises(anthropic.APIConnectionError):
        anthropic.Anthropic(api_key="placeholder", max_retries=0).models.list()

    # Taking them also stops the guard from failing this test
    assert set(take_attempts()) == {"api.elevenlabs.io", "api.anthropic.com"}
