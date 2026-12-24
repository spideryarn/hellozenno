"""Temporary: proves that the CI job can fail. Removed in the next commit."""

import requests


def test_ordinary_failure():
    assert 1 + 1 == 3


def test_swallowed_call_to_a_real_provider():
    try:
        requests.get("https://api.elevenlabs.io/v1/voices", timeout=5)
    except requests.RequestException:
        pass
