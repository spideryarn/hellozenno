"""Unexpected errors are logged in full, but the caller only gets a plain message."""

import anthropic
import httpx
import pytest
from flask import Flask
from loguru import logger

from db_models import SentenceAudio

from tests.fixtures_for_tests import TEST_TARGET_LANGUAGE_CODE, create_test_sentence
from utils.error_utils import (
    GENERIC_ERROR_MESSAGE,
    generation_error_message,
    register_server_error_handler,
)
from views.search_api import search_api_bp

DETAIL = "relation secret_table at db.internal does not exist"


def _fail(*args, **kwargs):
    raise RuntimeError(DETAIL)


@pytest.fixture
def client(client):
    # Development mode, because that is where detail is most likely to be let through
    client.application.config["IS_PRODUCTION"] = False
    client.application.register_blueprint(search_api_bp)
    return client


@pytest.fixture
def log_text():
    lines = []
    sink = logger.add(lines.append, format="{message}")
    yield lambda: "".join(lines)
    logger.remove(sink)


def _assert_hides_detail(response, status_code=500):
    assert response.status_code == status_code
    assert DETAIL not in response.get_data(as_text=True)


def test_shared_helper_hides_detail_and_logs_it(client, monkeypatch, log_text):
    monkeypatch.setattr("views.sourcedir_api.get_sourcedirs_for_language", _fail)

    response = client.get(f"/api/lang/sourcedir/{TEST_TARGET_LANGUAGE_CODE}/sources")

    _assert_hides_detail(response)
    assert response.get_json()["error"] == GENERIC_ERROR_MESSAGE
    assert DETAIL in log_text()


def test_phrase_preview_hides_detail(client, monkeypatch, log_text):
    monkeypatch.setattr("views.phrase_api.Phrase.select", _fail)

    response = client.get(f"/api/lang/phrase/{TEST_TARGET_LANGUAGE_CODE}/preview/hello")

    _assert_hides_detail(response)
    assert DETAIL in log_text()


def test_unified_search_hides_detail(client, monkeypatch, log_text):
    monkeypatch.setattr("views.search_api.find_or_create_wordform", _fail)

    response = client.get(f"/api/lang/{TEST_TARGET_LANGUAGE_CODE}/unified_search?q=hi")

    _assert_hides_detail(response)
    assert DETAIL in log_text()


def test_learn_audio_hides_detail(
    client, monkeypatch, log_text, fixture_for_testing_db
):
    sentence = create_test_sentence(fixture_for_testing_db)
    SentenceAudio.delete().execute()  # so that it has to generate some
    monkeypatch.setattr("views.learn_api.ensure_sentence_audio_variants", _fail)

    response = client.post(f"/api/lang/learn/sentence/{sentence.id}/ensure-audio")

    _assert_hides_detail(response)
    assert response.get_json()["error"] == "Audio generation failed"
    assert DETAIL in log_text()


@pytest.mark.parametrize("failing", ["get_db", "get_db_metrics"])
def test_health_check_hides_detail(client, monkeypatch, failing):
    monkeypatch.setattr(f"views.system_views.{failing}", _fail)

    _assert_hides_detail(client.get("/sys/health-check"))


def test_health_check_reports_a_failed_query_without_detail(client, monkeypatch):
    class BrokenDatabase:
        execute_sql = staticmethod(_fail)

    monkeypatch.setattr("views.system_views.get_db", BrokenDatabase)

    response = client.get("/sys/health-check")

    _assert_hides_detail(response)
    assert response.get_json()["database"]["connected"] is False


def test_healthy_check_does_not_describe_the_database(client):
    response = client.get("/sys/health-check")

    assert response.status_code == 200
    assert response.get_json()["status"] == "healthy"
    assert response.get_json()["database"] == {"connected": True}


@pytest.mark.parametrize("is_production", [True, False])
def test_unhandled_error_hides_detail(is_production, log_text):
    app = Flask(__name__)
    app.config["IS_PRODUCTION"] = is_production
    register_server_error_handler(app)
    app.add_url_rule("/api/broken", "broken", _fail)

    response = app.test_client().get("/api/broken")

    _assert_hides_detail(response)
    assert "Traceback" not in response.get_data(as_text=True)
    assert response.get_json()["message"] == GENERIC_ERROR_MESSAGE
    assert DETAIL in log_text()


def test_invalid_language_level_still_explains_itself(client):
    response = client.post(
        f"/api/lang/sourcefile/{TEST_TARGET_LANGUAGE_CODE}/generate",
        json={"language_level": "Z9"},
    )

    assert response.status_code == 400
    assert "Choose from: A1" in response.get_json()["error"]


@pytest.mark.parametrize("status, busy", [(429, True), (529, True), (404, False)])
def test_generation_error_message_says_when_the_ai_service_is_busy(status, busy):
    response = httpx.Response(status, request=httpx.Request("POST", "http://ai.test"))
    error = anthropic.APIStatusError("secret detail", response=response, body=None)
    message = generation_error_message(error, "test")
    assert ("busy" in message) == busy
    assert "secret" not in message
