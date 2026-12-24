"""Every route in the real app needs a login, unless it is listed in PUBLIC_ENDPOINTS.

A public route must not write to the database or start paid work for a signed-out reader.
"""

import sys
from contextlib import contextmanager

import pytest

from tests.fixtures_for_tests import (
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

PAID_FUNCTIONS = (
    "generate_gpt_from_template",
    "transcribe_audio",
    "ensure_audio_data",
)


@pytest.fixture
def signed_out_app(monkeypatch, fixture_for_testing_db):
    """The app as api/index.py builds it, with the real login check."""
    # Importing it would otherwise rewrite the frontend's generated files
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


def test_routes_need_a_login_unless_listed_as_public(signed_out_app):
    client = signed_out_app.test_client()
    open_routes = []
    for rule, method in routes(signed_out_app):
        if method == "GET" and rule.endpoint in PUBLIC_ENDPOINTS:
            continue
        with signed_out_app.test_request_context():
            url = signed_out_app.url_for(
                rule.endpoint, _method=method, **{arg: 1 for arg in rule.arguments}
            )
        status = client.open(url, method=method).status_code
        if status != 401:
            open_routes.append(f"{method} {rule} ({rule.endpoint}) gave {status}")
    assert not open_routes, "\n".join(open_routes)


def test_public_list_has_no_leftovers(signed_out_app):
    assert PUBLIC_ENDPOINTS <= {
        rule.endpoint for rule, method in routes(signed_out_app) if method == "GET"
    }


def test_public_routes_do_not_write_or_spend(
    signed_out_app, side_effects, fixture_for_testing_db
):
    db = fixture_for_testing_db
    data = create_complete_test_data(db)
    lemma, sentence = data["lemma"], data["sentence"]
    # create_complete_test_data returns the links to the sourcefile under these two names
    phrase, wordform = data["phrase"].phrase, data["wordform"].wordform
    sourcedir = data["sourcedirs"]["with_files"]
    unprocessed = create_test_sourcefile(
        db, sourcedir, filename="new.jpg", text_target="", text_english="", metadata={}
    )
    create_test_lemma(db, lemma="incomplete", translations=[])
    existing = {
        "target_language_code": TEST_TARGET_LANGUAGE_CODE,
        "sourcedir_slug": sourcedir.slug,
        "sourcefile_slug": data["sourcefile"].slug,
        "lemma": lemma.lemma,
        "wordform": wordform.wordform,
        "word": wordform.wordform,
        "phrase": phrase.canonical_form,
        "sentence_id": sentence.id,
        "filename": "img/favicon.ico",
    }
    # The second set has everything still to generate
    to_generate = {
        **existing,
        "sourcefile_slug": unprocessed.slug,
        "lemma": "incomplete",
        "wordform": "missing",
        "word": "missing",
    }
    missing = {**to_generate, "lemma": "missing"}

    client = signed_out_app.test_client()
    problems = []
    for rule, method in routes(signed_out_app):
        if method != "GET" or rule.endpoint not in PUBLIC_ENDPOINTS:
            continue
        slug = (phrase if "phrase" in rule.endpoint else sentence).slug
        for values in (existing, to_generate, missing):
            args = {arg: {**values, "slug": slug}[arg] for arg in rule.arguments}
            with signed_out_app.test_request_context():
                url = signed_out_app.url_for(rule.endpoint, **args)
            with side_effects() as seen:
                client.get(url)
            problems += [f"{rule.endpoint}: {effect}" for effect in seen]
    assert not problems, "\n".join(problems)
