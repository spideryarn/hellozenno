"""Shared test fixtures and configuration."""

import os
from urllib.parse import urlparse

# This has to come at the top, before we import config variables
# from `env_config` below, so that `PYTEST_CURRENT_TEST` has already been
# set before `env_config.is_testing()` runs
os.environ["PYTEST_CURRENT_TEST"] = "1"

# Next, so that it also covers what the imports below do
from tests.network_guard import (  # noqa: F401 (pytest finds the hooks here)
    pytest_collection_finish,
    pytest_runtest_call,
    pytest_runtest_teardown,
    pytest_sessionfinish,
)

import pytest
from pathlib import Path
from playhouse.postgres_ext import PostgresqlExtDatabase
from flask import Flask

from db_models import get_models
from tests.fixtures_for_tests import (
    TEST_TARGET_LANGUAGE_CODE,
    create_complete_test_data,
)
from views.core_views import core_views_bp
from views.wordform_views import wordform_views_bp
from views.lemma_views import lemma_views_bp
from views.sourcedir_views import sourcedir_views_bp
from views.sourcefile_views import sourcefile_views_bp
from views.phrase_views import phrase_views_bp
from views.sentence_views import sentence_views_bp
from views.search_views import search_views_bp
from views.auth_views import auth_views_bp
from views.system_views import system_views_bp
from views.languages_views import languages_views_bp

# Commented out missing API blueprint
# from views.core_api import core_api_bp
from views.wordform_api import wordform_api_bp
from views.lemma_api import lemma_api_bp
from views.phrase_api import phrase_api_bp
from views.sourcedir_api import sourcedir_api_bp
from views.sourcefile_api import sourcefile_api_bp
from views.sentence_api import sentence_api_bp
from views.flashcard_api import flashcard_api_bp
from views.learn_api import learn_api_bp
from views.sourcefile_api_processing import sourcefile_processing_api_bp
from tests.mocks.audio_mocks import FakeElevenLabs
from tests.mocks.search_mocks import mock_quick_search_for_wordform
from utils.db_connection import init_db
from views.flashcard_views import flashcard_views_bp
from utils.migration_router import ReplaySafeRouter
from utils.env_config import (
    DATABASE_URL,
    is_testing,
)

# Derived from get_models() rather than duplicated: a hand-maintained copy drifts
# silently, and because the fixture below binds everything in this list itself,
# the suite stays green while the app leaves the missing model unbound.
MODELS = get_models()

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


@pytest.fixture(scope="session", autouse=True)
def ensure_test_config():
    """Load and validate test configuration."""
    # Verify we're in test mode
    assert is_testing(), "Tests must be run with pytest"

    # Parse DATABASE_URL
    db_url = urlparse(DATABASE_URL.get_secret_value())

    # Safety checks for test database
    assert db_url.path.endswith(
        "_test"
    ), f"Test database name must end with '_test', got {db_url.path}"
    assert db_url.hostname == "localhost", "Test database host must be localhost"


@pytest.fixture(scope="session")
def fixture_for_testing_db():
    """Create a test database connection."""
    # Parse DATABASE_URL
    db_url = urlparse(DATABASE_URL.get_secret_value())

    database = PostgresqlExtDatabase(
        db_url.path.lstrip("/"),  # Remove leading slash from path to get database name
        user=db_url.username,
        password=db_url.password,
        host=db_url.hostname,
        port=db_url.port or 5432,  # Default to 5432 if port not specified
    )

    # Bind models to database
    for model in MODELS:
        model._meta.database = database

    # Create tables
    database.connect()

    # Ensure Supabase auth schema and minimal users table exist for FK references
    try:
        database.execute_sql("CREATE SCHEMA IF NOT EXISTS auth;")
        database.execute_sql(
            """
            CREATE TABLE IF NOT EXISTS auth.users (
                id UUID PRIMARY KEY,
                email TEXT,
                created_at TIMESTAMP,
                last_sign_in_at TIMESTAMP
            );
            """
        )
        # Add columns if table already exists but is missing them
        database.execute_sql(
            "ALTER TABLE auth.users ADD COLUMN IF NOT EXISTS created_at TIMESTAMP;"
        )
        database.execute_sql(
            "ALTER TABLE auth.users ADD COLUMN IF NOT EXISTS last_sign_in_at TIMESTAMP;"
        )
    except Exception:
        # If running on an engine without schema support, ignore
        pass

    # Build the tables from the migrations, as production does. Building them from the models would
    # hide any difference between the two, which is how saving lemma audio stayed broken unnoticed.
    for table in database.get_tables():
        database.execute_sql(f'DROP TABLE IF EXISTS "{table}" CASCADE')
    ReplaySafeRouter(database, migrate_dir=str(MIGRATIONS_DIR)).run()

    # Ensure a dummy auth user exists matching the test g.user_id used in fixtures
    try:
        database.execute_sql(
            """
            INSERT INTO auth.users (id, email)
            VALUES ('00000000-0000-0000-0000-000000000000', 'test@example.com')
            ON CONFLICT (id) DO NOTHING;
            """
        )
    except Exception:
        pass

    yield database

    # Cleanup
    database.close()


@pytest.fixture(autouse=True)
def clean_tables(fixture_for_testing_db):
    """Clean all tables between tests using TRUNCATE."""
    with fixture_for_testing_db.atomic():
        fixture_for_testing_db.execute_sql(
            "TRUNCATE TABLE {} CASCADE".format(
                ", ".join(f'"{model._meta.table_name}"' for model in reversed(MODELS))
            )
        )
    yield


@pytest.fixture
def test_data(fixture_for_testing_db):
    """Create test data in the database."""
    return create_complete_test_data(fixture_for_testing_db)


@pytest.fixture
def client(fixture_for_testing_db):
    """Create a test client with database connection."""
    app = Flask(
        "app", root_path=os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    )
    app.config["TESTING"] = True
    app.config["SECRET_KEY"] = "test_key"

    # Initialize database
    init_db(app, fixture_for_testing_db)

    # Register blueprints
    app.register_blueprint(core_views_bp)
    app.register_blueprint(languages_views_bp)
    app.register_blueprint(wordform_views_bp)
    app.register_blueprint(lemma_views_bp)
    app.register_blueprint(sourcedir_views_bp)
    app.register_blueprint(sourcefile_views_bp)
    app.register_blueprint(phrase_views_bp)
    app.register_blueprint(sentence_views_bp)
    app.register_blueprint(search_views_bp)
    app.register_blueprint(auth_views_bp)
    app.register_blueprint(system_views_bp)
    app.register_blueprint(flashcard_views_bp)
    # Register API blueprints
    # Commented out missing API blueprint
    # app.register_blueprint(core_api_bp)
    app.register_blueprint(wordform_api_bp)
    app.register_blueprint(lemma_api_bp)
    app.register_blueprint(phrase_api_bp)
    app.register_blueprint(sourcedir_api_bp)
    app.register_blueprint(sourcefile_api_bp)
    app.register_blueprint(sentence_api_bp)
    app.register_blueprint(learn_api_bp)
    app.register_blueprint(flashcard_api_bp)
    app.register_blueprint(sourcefile_processing_api_bp)

    # Register custom context processors for testing
    from utils.url_registry import endpoint_for, generate_route_registry

    # Create route registry for tests
    with app.app_context():
        route_registry = generate_route_registry(app)

        @app.context_processor
        def inject_routes():
            """Make route registry available to all templates."""
            return {
                "route_registry": route_registry,
                "endpoint_for": endpoint_for,  # Make endpoint_for available in all templates
            }

        # Create our own minimal function that matches production
        @app.context_processor
        def inject_base_view_functions():
            """Inject minimal view functions needed by the base template.

            This matches the function in api/index.py without importing it directly.
            """
            from views.languages_views import languages_list_vw
            from views.search_views import search_landing_vw

            return {
                # Only the functions required by base.jinja
                "languages_list_vw": languages_list_vw,
                "search_landing_vw": search_landing_vw,
            }

    with app.test_client() as client:
        yield client


@pytest.fixture(autouse=True)
def bypass_api_auth(monkeypatch, client):
    """Bypass API auth for tests that don't care about authentication.

    Sets a dummy user and profile so @api_auth_required passes without touching DB or external services.
    """
    from utils import auth_utils

    def fake_attempt():
        from flask import g

        g.user = {
            "id": "00000000-0000-0000-0000-000000000000",
            "email": "test@example.com",
        }
        g.user_id = g.user["id"]
        # Non-None sentinel to satisfy decorator checks without DB
        g.profile = {"id": 1}
        return True

    monkeypatch.setattr(auth_utils, "_attempt_authentication_and_set_g", fake_attempt)

    # Also ensure g is set for every request served by the test client
    @client.application.before_request
    def _inject_test_user():
        from flask import g as _g

        _g.user = {
            "id": "00000000-0000-0000-0000-000000000000",
            "email": "test@example.com",
        }
        _g.user_id = _g.user["id"]
        _g.profile = {"id": 1}


@pytest.fixture
def as_admin(monkeypatch, bypass_api_auth):
    """Sign the test user in as an admin, who may change items that somebody else added."""
    from flask import g

    from utils import auth_utils

    sign_in = auth_utils._attempt_authentication_and_set_g

    def sign_in_as_admin():
        g.is_admin = True
        return sign_in()

    monkeypatch.setattr(
        auth_utils, "_attempt_authentication_and_set_g", sign_in_as_admin
    )


# Note: Avoid pushing a global app or request context here to prevent teardown conflicts


@pytest.fixture(autouse=True)
def elevenlabs(monkeypatch):
    """Fake ElevenLabs' server, so that tests never use the network or our credit."""
    fake = FakeElevenLabs()
    monkeypatch.setattr("utils.audio_utils._elevenlabs_client", fake.client)
    return fake


@pytest.fixture(autouse=True)
def mock_llm_autouse(monkeypatch):
    """Mock LLM template calls globally to avoid external API usage in tests.

    Returns minimal, well-formed shapes per template to satisfy code paths.
    """
    from pathlib import Path

    def _fake_generate(*args, **kwargs):
        template_name = None
        tmpl = kwargs.get("prompt_template")
        if isinstance(tmpl, Path):
            template_name = tmpl.stem
        # Default to context hint when template path isn't provided
        if template_name is None:
            context = kwargs.get("context_d", {}) or {}
            if {"wordform", "target_language_name"}.issubset(set(context.keys())):
                template_name = "quick_search_for_wordform"

        # Route based on template
        if template_name == "quick_search_for_wordform":
            return {
                "wordform": None,
                "lemma": None,
                "part_of_speech": None,
                "translations": [],
                "inflection_type": None,
                "possible_misspellings": ["test"],
            }, {}
        if template_name == "metadata_for_lemma":
            return {
                "lemma": "test",
                "translations": ["test"],
                "part_of_speech": "noun",
                "etymology": "",
                "commonality": 0.5,
                "guessability": 0.5,
                "register": "neutral",
                "example_usage": [],
                "example_wordforms": ["test"],
            }, {}
        if template_name == "generate_sentence_flashcards":
            # Minimal, well-formed fake sentences for Learn flow
            return {
                "sentences": [
                    {
                        "sentence": "Το βιβλίο είναι ενδιαφέρον.",
                        "translation": "The book is interesting.",
                        "lemma_words": ["βιβλίο", "ενδιαφέρων"],
                        "language_level": "A1",
                    },
                    {
                        "sentence": "Η μουσική είναι όμορφη.",
                        "translation": "The music is beautiful.",
                        "lemma_words": ["μουσική", "όμορφος"],
                        "language_level": "A1",
                    },
                ]
            }, {}
        if template_name == "extract_phrases_from_text":
            return {"phrases": [], "source": {"txt_tgt": ""}}, {}
        if template_name == "extract_tricky_wordforms":
            return {"wordforms": []}, {}
        if template_name in {"extract_text_from_image", "extract_text_from_html"}:
            return "", {}
        if template_name in {"translate_to_english", "translate_from_english"}:
            return "", {}
        # Fallback generic
        response_json = kwargs.get("response_json", False)
        return ({}, {}) if response_json else ("", {})

    # Patch both local utils and gjdutils import site
    monkeypatch.setattr(
        "utils.vocab_llm_utils.generate_gpt_from_template", _fake_generate
    )
    try:
        monkeypatch.setattr(
            "gjdutils.llm_utils.generate_gpt_from_template", _fake_generate
        )
    except Exception:
        pass
