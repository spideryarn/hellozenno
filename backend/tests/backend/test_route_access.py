"""Every route in the real app needs a login, unless it is listed in PUBLIC_ENDPOINTS.

A public route must not write to the database or start paid work for a signed-out reader. Only
admins get other people's email addresses or profiles.
"""

import sys
from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4

import pytest

from db_models import AuthUser, LemmaAudio, Profile, Sentence
from tests.fixtures_for_tests import (
    SAMPLE_LEMMA_DATA,
    TEST_TARGET_LANGUAGE_CODE,
    create_complete_test_data,
    create_test_lemma,
    create_test_sourcefile,
)
from utils import auth_utils
from utils.db_connection import init_db

real_authentication = auth_utils._attempt_authentication_and_set_g

# Read-only, and the same for everybody. Think twice before adding to this.
PUBLIC_ENDPOINTS = {
    "static",
    "core_views.experim_vw",
    "core_views.favicon_vw",
    "core_views.home_vw",
    "flashcard_api.flashcard_landing_api",
    "flashcard_api.flashcard_sentence_api",
    "flashcard_api.random_flashcard_api",
    "flashcard_views.flashcard_landing_vw",
    "flashcard_views.flashcard_sentence_vw",
    "flashcard_views.random_flashcard_vw",
    "languages_api.get_language_name_api",
    "languages_api.get_languages_api",
    "languages_views.languages_list_vw",
    "lemma_api.get_lemma_audio_stream_api",
    "lemma_api.get_lemma_audio_variants_api",
    "lemma_api.get_lemma_data_api",
    "lemma_api.get_lemma_metadata_api",
    "lemma_api.lemmas_list_api",
    "lemma_views.get_lemma_metadata_vw",
    "lemma_views.lemmas_list_vw",
    "phrase_api.get_phrase_metadata_api",
    "phrase_api.phrase_preview_api",
    "phrase_api.phrases_list_api",
    "phrase_views.get_phrase_metadata_vw",
    "phrase_views.phrases_list_vw",
    "search_api.search_landing_api",
    "search_api.search_word_api",
    "search_views.search_landing_vw",
    "search_views.search_word_vw",
    "sentence_api.get_random_sentence_api",
    "sentence_api.get_sentence_audio_api",
    "sentence_api.get_sentence_audio_by_language_api",
    "sentence_api.get_sentence_audio_variants_api",
    "sentence_api.get_sentence_by_slug_api",
    "sentence_api.sentences_list_api",
    "sentence_views.get_sentence_vw",
    "sentence_views.sentences_list_vw",
    "sourcedir_api.get_sourcedirs_for_language_api",
    "sourcedir_api.sourcefiles_for_sourcedir_api",
    "sourcedir_views.sourcedirs_for_language_vw",
    "sourcedir_views.sourcefiles_for_sourcedir_vw",
    "sourcefile_api.inspect_sourcefile_api",
    "sourcefile_api.inspect_sourcefile_audio_api",
    "sourcefile_api.inspect_sourcefile_image_api",
    "sourcefile_api.inspect_sourcefile_phrases_api",
    "sourcefile_api.inspect_sourcefile_text_api",
    "sourcefile_api.inspect_sourcefile_translation_api",
    "sourcefile_api.inspect_sourcefile_words_api",
    "sourcefile_processing_api.sourcefile_status_api",
    "sourcefile_views.download_sourcefile_vw",
    "sourcefile_views.inspect_sourcefile_phrases_vw",
    "sourcefile_views.inspect_sourcefile_text_vw",
    "sourcefile_views.inspect_sourcefile_vw",
    "sourcefile_views.inspect_sourcefile_words_vw",
    "sourcefile_views.next_sourcefile_vw",
    "sourcefile_views.play_sourcefile_audio_vw",
    "sourcefile_views.prev_sourcefile_vw",
    "sourcefile_views.sourcefile_sentences_vw",
    "sourcefile_views.view_sourcefile_vw",
    "system_views.health_check_vw",
    "system_views.route_test_vw",
    "wordform_api.get_mp3_api",
    "wordform_api.get_wordform_metadata_api",
    "wordform_api.word_preview_api",
    "wordform_api.wordforms_list_api",
    "wordform_views.get_wordform_metadata_vw",
    "wordform_views.wordforms_list_vw",
}

# The old pages are left out, as is get_mp3_api: it serves a file we don't have here
API_ENDPOINTS = {
    endpoint for endpoint in PUBLIC_ENDPOINTS if endpoint.split(".")[0].endswith("_api")
} - {"wordform_api.get_mp3_api"}

PAID_FUNCTIONS = (
    "generate_gpt_from_template",
    "transcribe_audio",
    "ensure_audio_data",
)


@pytest.fixture
def real_app(monkeypatch, fixture_for_testing_db):
    """The app as api/index.py builds it, with the real login check."""
    # Importing it would otherwise redirect the logs of later tests, and rewrite the frontend's
    # generated files
    monkeypatch.setattr("utils.logging_utils.setup_logging", lambda **kwargs: None)
    monkeypatch.setattr("utils.url_registry.generate_typescript_routes", lambda app: "")
    monkeypatch.setattr(
        "utils.language_data_generator.generate_typescript_language_data",
        lambda app: "",
    )
    from api.index import app

    init_db(test_db=fixture_for_testing_db)
    monkeypatch.setattr(
        auth_utils, "_attempt_authentication_and_set_g", real_authentication
    )
    return app


@pytest.fixture
def side_effects(monkeypatch, fixture_for_testing_db):
    """Collects database writes and paid calls, even if the route hides the error."""
    seen = []

    def paid(name):
        def call(*args, **kwargs):
            seen.append(name)
            raise RuntimeError(f"{name} was called")

        return call

    for module_name, module in list(sys.modules.items()):
        if module_name.split(".")[0] in ("utils", "views", "gjdutils"):
            for name in PAID_FUNCTIONS:
                if hasattr(module, name):
                    monkeypatch.setattr(module, name, paid(name))

    execute_sql = fixture_for_testing_db.execute_sql

    def recording_execute_sql(sql, *args, **kwargs):
        if sql.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            seen.append(sql)
        return execute_sql(sql, *args, **kwargs)

    @contextmanager
    def recording():
        seen.clear()
        with monkeypatch.context() as m:
            m.setattr(fixture_for_testing_db, "execute_sql", recording_execute_sql)
            yield seen

    return recording


def routes(app):
    """(rule, method) for everything a browser can ask for."""
    return [
        (rule, method)
        for rule in app.url_map.iter_rules()
        for method in sorted(rule.methods - {"HEAD", "OPTIONS"})
    ]


def test_routes_need_a_login_unless_listed_as_public(real_app):
    client = real_app.test_client()
    open_routes = []
    for rule, method in routes(real_app):
        if method == "GET" and rule.endpoint in PUBLIC_ENDPOINTS:
            continue
        with real_app.test_request_context():
            url = real_app.url_for(
                rule.endpoint, _method=method, **{arg: 1 for arg in rule.arguments}
            )
        status = client.open(url, method=method).status_code
        if status != 401:
            open_routes.append(f"{method} {rule} ({rule.endpoint}) gave {status}")
    assert not open_routes, "\n".join(open_routes)


def test_public_list_has_no_leftovers(real_app):
    assert PUBLIC_ENDPOINTS <= {
        rule.endpoint for rule, method in routes(real_app) if method == "GET"
    }


def test_public_routes_do_not_write_or_spend(
    real_app, side_effects, fixture_for_testing_db
):
    db = fixture_for_testing_db
    data = create_complete_test_data(db)
    sentence = data["sentence"]
    lemma = create_test_lemma(db, **SAMPLE_LEMMA_DATA)
    LemmaAudio.create(lemma=lemma, provider="elevenlabs", audio_data=b"x", metadata={})
    # create_complete_test_data returns the links to the sourcefile under these two names
    phrase, wordform = data["phrase"].phrase, data["wordform"].wordform
    sourcedir = data["sourcedirs"]["with_files"]
    unprocessed = create_test_sourcefile(
        db, sourcedir, filename="new.jpg", text_target="", text_english="", metadata={}
    )
    create_test_lemma(db, lemma="incomplete", translations=[])
    unrecorded = Sentence.create(
        target_language_code=TEST_TARGET_LANGUAGE_CODE, sentence="new", translation="new"
    )
    existing = {
        "target_language_code": TEST_TARGET_LANGUAGE_CODE,
        "sourcedir_slug": sourcedir.slug,
        "sourcefile_slug": data["sourcefile"].slug,
        "lemma": lemma.lemma,
        "wordform": wordform.wordform,
        "word": wordform.wordform,
        "phrase": phrase.canonical_form,
        "sentence": sentence,
        "filename": "img/favicon.ico",
    }
    # The second set has everything still to generate
    to_generate = {
        **existing,
        "sourcefile_slug": unprocessed.slug,
        "lemma": "incomplete",
        "wordform": "missing",
        "word": "missing",
        "sentence": unrecorded,
    }
    missing = {**to_generate, "lemma": "missing"}

    client = real_app.test_client()
    problems = []
    for rule, method in routes(real_app):
        if method != "GET" or rule.endpoint not in PUBLIC_ENDPOINTS:
            continue
        for values in (existing, to_generate, missing):
            shown = phrase if "phrase" in rule.endpoint else values["sentence"]
            values = {**values, "slug": shown.slug, "sentence_id": values["sentence"].id}
            args = {arg: values[arg] for arg in rule.arguments}
            with real_app.test_request_context():
                url = real_app.url_for(rule.endpoint, **args)
            with side_effects() as seen:
                status = client.get(url).status_code
            problems += [f"{rule.endpoint}: {effect}" for effect in seen]
            # Signed-out readers can still see what exists
            if values["lemma"] == lemma.lemma and rule.endpoint in API_ENDPOINTS:
                if status != 200:
                    problems.append(f"{rule.endpoint} gave {status}")
    assert not problems, "\n".join(problems)


ME = "00000000-0000-0000-0000-000000000000"
SOMEONE_ELSE = str(uuid4())
THEIR_EMAIL = "someone.else@example.com"
THEIR_LANGUAGE = "their-language"


@pytest.fixture
def someone_else(fixture_for_testing_db):
    AuthUser.insert(id=SOMEONE_ELSE, email=THEIR_EMAIL).execute()
    yield
    AuthUser.delete().where(AuthUser.id == SOMEONE_ELSE).execute()


@pytest.mark.parametrize("is_admin", [False, True])
def test_only_admins_get_other_peoples_details(
    real_app, someone_else, side_effects, monkeypatch, fixture_for_testing_db, is_admin
):
    db = fixture_for_testing_db
    Profile.create(user_id=SOMEONE_ELSE, target_language_code=THEIR_LANGUAGE)
    Profile.create(user_id=ME, admin_granted_at=datetime.now() if is_admin else None)
    monkeypatch.setattr(
        auth_utils, "get_current_user", lambda: {"id": ME, "email": "test@example.com"}
    )
    data = create_complete_test_data(db)
    phrase, wordform = data["phrase"].phrase, data["wordform"].wordform
    sourcedir = data["sourcedirs"]["with_files"]
    for item in (
        sourcedir,
        data["sourcefile"],
        data["lemma"],
        data["sentence"],
        phrase,
        wordform,
    ):
        type(item).update(created_by=SOMEONE_ELSE).where(type(item).id == item.id).execute()
    # A new kind of argument has to be added here. Use the other person's where it's about a user.
    values = {
        "target_language_code": TEST_TARGET_LANGUAGE_CODE,
        "sourcedir_slug": sourcedir.slug,
        "sourcefile_slug": data["sourcefile"].slug,
        "lemma": data["lemma"].lemma,
        "wordform": wordform.wordform,
        "word": wordform.wordform,
        "phrase": phrase.canonical_form,
        "sentence_id": data["sentence"].id,
        "filename": "img/favicon.ico",
        "user_id": SOMEONE_ELSE,
    }

    client = real_app.test_client()
    shown_by, statuses, bodies = set(), {}, {}
    # Deleting comes last, so that everything else has something to show
    for rule, method in sorted(
        routes(real_app), key=lambda r: (r[1] == "DELETE", "delete" in r[0].endpoint)
    ):
        slug = (phrase if "phrase" in rule.endpoint else data["sentence"]).slug
        args = {arg: {**values, "slug": slug}[arg] for arg in rule.arguments}
        with real_app.test_request_context():
            url = real_app.url_for(rule.endpoint, _method=method, **args)
        with side_effects():
            response = client.open(
                url,
                method=method,
                query_string={"user_id": SOMEONE_ELSE},
                json=None if method == "GET" else {"target_language_code": "el"},
            )
        body = bodies[rule.endpoint] = response.data
        statuses[rule.endpoint] = response.status_code
        if THEIR_EMAIL.encode() in body or THEIR_LANGUAGE.encode() in body:
            shown_by.add(rule.endpoint)
    # The routes about users got as far as answering
    for endpoint, status in statuses.items():
        if endpoint.startswith(("auth_api.", "profile_api.", "admin_api.")):
            forbidden = endpoint == "admin_api.list_users" and not is_admin
            assert (endpoint, status) == (endpoint, 403 if forbidden else 200)
    # The admin run shows that the test would notice either of them
    if is_admin:
        users = bodies["admin_api.list_users"]
        assert THEIR_EMAIL.encode() in users and THEIR_LANGUAGE.encode() in users
    assert shown_by == ({"admin_api.list_users"} if is_admin else set())
