"""Only the person who added something, or an admin, may delete, rename or move it."""

import io
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from unittest.mock import Mock
from uuid import uuid4

import psycopg2
import pytest
from peewee import OperationalError
from psycopg2.errors import DeadlockDetected, QueryCanceled

from db_models import (
    AuthUser,
    Lemma,
    LemmaAudio,
    LemmaExampleSentence,
    Phrase,
    Profile,
    Sentence,
    SentenceLemma,
    Sourcedir,
    Sourcefile,
    SourcefilePhrase,
    SourcefileWordform,
    UserLemma,
    Wordform,
)
from tests.fixtures_for_tests import (
    SAMPLE_LEMMA_DATA,
    SAMPLE_PHRASE_DATA,
    TEST_TARGET_LANGUAGE_CODE,
    create_complete_test_data,
    create_test_lemma,
    create_test_phrase,
    create_test_sourcefile,
    create_test_wordform,
)
from utils import auth_utils, sourcefile_utils, vocab_llm_utils
from utils.env_config import DATABASE_URL
from utils.lang_utils import get_language_name
from utils.sentence_utils import generate_sentence
from utils.url_registry import endpoint_for
from views import (
    learn_api,
    lemma_api,
    phrase_api,
    sentence_api,
    sourcedir_api,
    sourcefile_api,
    wordform_api,
)

real_authentication = auth_utils._attempt_authentication_and_set_g

ME = str(uuid4())
SOMEONE_ELSE = str(uuid4())
REFUSED = {
    "error": "Forbidden",
    "reason": "not_creator",
    "message": "Only the person who added this, or an admin, can do that.",
}

# Every route that deletes, renames or moves something: the item, how to call it, and the new values
ACTIONS = {
    lemma_api.delete_lemma_api: ("lemma", "POST", None),
    wordform_api.delete_wordform_api: ("wordform", "POST", None),
    phrase_api.delete_phrase_api: ("phrase", "POST", None),
    sentence_api.delete_sentence_api: ("sentence", "DELETE", None),
    sentence_api.rename_sentence_api: ("sentence", "PUT", {"new_text": "Νέο"}),
    sourcedir_api.delete_sourcedir_api: ("empty_dir", "DELETE", None),
    sourcedir_api.rename_sourcedir_api: ("empty_dir", "PUT", {"new_name": "new"}),
    sourcedir_api.update_sourcedir_language_api: (
        "empty_dir",
        "PUT",
        {"target_language_code": "fr"},
    ),
    sourcefile_api.delete_sourcefile_api: ("sourcefile", "DELETE", None),
    sourcefile_api.rename_sourcefile_api: ("sourcefile", "PUT", {"new_name": "new"}),
    sourcefile_api.move_sourcefile_api: (
        "sourcefile",
        "PUT",
        {"new_sourcedir_slug": "empty-dir"},
    ),
    # Replaces the recording that is already there
    sourcefile_api.generate_sourcefile_audio_api: ("sourcefile", "POST", None),
}

# Anyone signed in can use these: they add things, or change only the reader's own settings
OPEN_TO_ALL = {
    "auth_views.profile_page_vw",
    "learn_api.ensure_sentence_audio_api",
    "learn_api.learn_sourcefile_generate_api",
    "lemma_api.complete_lemma_metadata_api",
    "lemma_api.ensure_lemma_audio_api",
    "lemma_api.ignore_lemma_api",
    "lemma_api.unignore_lemma_api",
    "sentence_api.ensure_sentence_audio_api",
    "sourcedir_api.create_sourcedir_api",
    "sourcedir_api.update_sourcedir_description_api",
    "sourcedir_api.upload_sourcedir_new_sourcefile_api",
    "sourcefile_api.add_sourcefile_from_youtube_api",
    "sourcefile_api.create_sourcefile_from_text_api",
    "sourcefile_api.create_sourcefile_from_url_api",
    "sourcefile_api.generate_sourcefile_api",
    "sourcefile_api.process_individual_words_api",
    "sourcefile_api.process_sourcefile_api",
    "sourcefile_api.update_sourcefile_description_api",
    "sourcefile_processing_api.extract_text_api",
    "sourcefile_processing_api.process_phrases_api",
    "sourcefile_processing_api.process_wordforms_api",
    "sourcefile_processing_api.translate_api",
}


@pytest.fixture
def items(fixture_for_testing_db):
    for user_id in (ME, SOMEONE_ELSE):
        AuthUser.insert(id=user_id, email=f"{user_id}@example.com").execute()
    data = create_complete_test_data(fixture_for_testing_db)
    yield {
        "lemma": data["lemma"],
        "wordform": data["wordform"].wordform,
        "phrase": data["phrase"].phrase,
        "sentence": data["sentence"],
        "sourcedir": data["sourcedirs"]["with_files"],
        "empty_dir": data["sourcedirs"]["empty"],
        "sourcefile": data["sourcefile"],
    }
    AuthUser.delete().where(AuthUser.id.in_([ME, SOMEONE_ELSE])).execute()


@pytest.fixture
def sign_in(monkeypatch):
    def sign_in(is_admin=False):
        Profile.create(user_id=ME, admin_granted_at=datetime.now() if is_admin else None)
        user = {"id": ME, "email": "test@example.com"}
        monkeypatch.setattr(auth_utils, "get_current_user", lambda: user)
        monkeypatch.setattr(
            auth_utils, "_attempt_authentication_and_set_g", real_authentication
        )

    return sign_in


def set_creator(item, user_id):
    type(item).update(created_by=user_id).where(type(item).id == item.id).execute()


def row(item):
    return type(item).select().where(type(item).id == item.id).dicts().first()


def call(client, view, items):
    kind, method, body = ACTIONS[view]
    item = items[kind]
    values = {
        "target_language_code": TEST_TARGET_LANGUAGE_CODE,
        "lemma": items["lemma"].lemma,
        "wordform": items["wordform"].wordform,
        "slug": getattr(item, "slug", None),
        "sourcedir_slug": items["sourcedir" if kind == "sourcefile" else "empty_dir"].slug,
        "sourcefile_slug": items["sourcefile"].slug,
    }
    adapter = client.application.url_map.bind("localhost")
    rule = next(client.application.url_map.iter_rules(endpoint_for(view)))
    url = adapter.build(rule.endpoint, {name: values[name] for name in rule.arguments})
    return client.open(url, method=method, json=body)


@pytest.mark.parametrize("view", ACTIONS, ids=lambda view: view.__name__)
@pytest.mark.parametrize(
    "creator, is_admin, allowed",
    [
        pytest.param(ME, False, True, id="creator"),
        pytest.param(SOMEONE_ELSE, False, False, id="another user"),
        pytest.param(SOMEONE_ELSE, True, True, id="admin"),
        pytest.param(None, False, False, id="no recorded creator"),
        pytest.param(None, True, True, id="no recorded creator, admin"),
    ],
)
def test_only_the_creator_or_an_admin(
    client, items, sign_in, elevenlabs, view, creator, is_admin, allowed
):
    # Everything around the item is somebody else's, or mine when I should be refused
    for item in items.values():
        set_creator(item, SOMEONE_ELSE if allowed else ME)
    item = items[ACTIONS[view][0]]
    set_creator(item, creator)
    if view == lemma_api.delete_lemma_api:
        set_creator(items["wordform"], creator)
    sign_in(is_admin)
    before = row(item)

    response = call(client, view, items)

    if allowed:
        assert response.status_code in (200, 204), response.data
        assert row(item) != before
    else:
        assert response.status_code == 403
        assert response.get_json() == REFUSED
        assert row(item) == before


def test_every_deleting_or_editing_route_is_covered(client):
    editing = {
        rule.endpoint
        for rule in client.application.url_map.iter_rules()
        if rule.methods & {"DELETE", "PATCH", "POST", "PUT"} or "delete" in rule.rule
    }
    assert editing <= {endpoint_for(view) for view in ACTIONS} | OPEN_TO_ALL


def test_a_folder_with_files_cannot_be_deleted_even_by_an_admin(client, items, sign_in):
    sign_in(is_admin=True)
    items["empty_dir"] = items["sourcedir"]
    response = call(client, sourcedir_api.delete_sourcedir_api, items)
    assert response.status_code == 400
    assert response.get_json()["message"] == "Cannot delete directory that contains files"
    assert row(items["sourcefile"])


@pytest.mark.parametrize("file_creator", [ME, SOMEONE_ELSE, None])
@pytest.mark.parametrize("is_admin", [False, True])
def test_other_peoples_files_need_an_admin_to_change_language(
    client, items, sign_in, is_admin, file_creator
):
    sign_in(is_admin)
    items["empty_dir"] = items["sourcedir"]
    set_creator(items["sourcedir"], ME)
    set_creator(items["sourcefile"], file_creator)
    response = call(client, sourcedir_api.update_sourcedir_language_api, items)
    if is_admin or file_creator == ME:
        assert response.status_code == 204
    else:
        assert response.status_code == 403
        assert "Other people have added files" in response.get_json()["message"]
        assert row(items["sourcedir"])["target_language_code"] == "el"


def test_deleting_a_file_keeps_its_words_and_phrases(client, items, sign_in):
    sign_in()
    set_creator(items["sourcefile"], ME)
    for kind in ("lemma", "wordform", "phrase", "sourcedir"):
        set_creator(items[kind], SOMEONE_ELSE)
    assert call(client, sourcefile_api.delete_sourcefile_api, items).status_code == 204
    for kind in ("lemma", "wordform", "phrase", "sourcedir"):
        assert row(items[kind]), kind


def test_a_lemma_goes_even_if_others_recorded_or_ignored_it(client, items, sign_in):
    sign_in()
    lemma = items["lemma"]
    set_creator(lemma, ME)
    set_creator(items["wordform"], ME)
    LemmaAudio.create(
        lemma=lemma,
        provider="elevenlabs",
        audio_data=b"x",
        metadata={},
        created_by=SOMEONE_ELSE,
    )
    UserLemma.create(user_id=SOMEONE_ELSE, lemma=lemma, ignored_dt=datetime.now())
    assert call(client, lemma_api.delete_lemma_api, items).status_code == 204
    assert not row(lemma)


@pytest.mark.parametrize("wordform_creator", [SOMEONE_ELSE, None])
@pytest.mark.parametrize("is_admin", [False, True])
def test_a_lemma_with_other_peoples_word_forms_needs_an_admin(
    client, items, sign_in, is_admin, wordform_creator
):
    sign_in(is_admin)
    set_creator(items["lemma"], ME)
    set_creator(items["wordform"], wordform_creator)
    response = call(client, lemma_api.delete_lemma_api, items)
    if is_admin:
        assert response.status_code == 204
    else:
        assert response.status_code == 403
        assert "Other people have added word forms" in response.get_json()["message"]
        assert row(items["lemma"]) and row(items["wordform"])


@pytest.mark.parametrize("creator", [ME, SOMEONE_ELSE])
def test_a_recording_added_meanwhile_is_kept(
    client, items, sign_in, monkeypatch, creator
):
    sign_in()
    sourcefile = items["sourcefile"]
    set_creator(sourcefile, creator)
    Sourcefile.update(audio_data=None).execute()

    def slow_recording(*args):
        Sourcefile.update(audio_data=b"theirs").execute()
        return b"mine"

    monkeypatch.setattr(sourcefile_api, "ensure_audio_data", slow_recording)
    response = call(client, sourcefile_api.generate_sourcefile_audio_api, items)
    assert response.status_code == 204
    assert bytes(row(sourcefile)["audio_data"]) == b"theirs"


def test_processing_keeps_a_rename_and_a_recording_made_meanwhile(items, monkeypatch):
    sourcefile = items["sourcefile"]
    Sourcefile.update(text_target="", text_english="", audio_data=None).execute()
    meanwhile = {
        "filename": "renamed.txt",
        "slug": "renamed-txt",
        "sourcedir": items["empty_dir"].id,
        "description": "new",
        "audio_data": b"new",
    }

    def slow_text(*args, **kwargs):
        Sourcefile.update(meanwhile).execute()
        return "κείμενο", {}

    def slow_translation(*args, **kwargs):
        Sourcefile.update(meanwhile).execute()
        return "text", {}

    monkeypatch.setattr(sourcefile_utils, "get_text_from_sourcefile", slow_text)
    monkeypatch.setattr(sourcefile_utils, "translate_to_english", slow_translation)
    for process in (
        sourcefile_utils.ensure_text_extracted,
        sourcefile_utils.ensure_translation,
    ):
        loaded = Sourcefile.get_by_id(sourcefile.id)
        Sourcefile.update(filename="old.txt", slug="old-txt", audio_data=None).execute()
        process(loaded)
        saved = row(sourcefile)
        saved["audio_data"] = bytes(saved["audio_data"])
        assert {key: saved[key] for key in meanwhile} == meanwhile
    assert (saved["text_target"], saved["text_english"]) == ("κείμενο", "text")


@pytest.mark.parametrize(
    "path, method, body",
    [
        ("sourcedir/el", "POST", {"path": "!!!"}),
        ("sourcedir/el/empty-dir/rename", "PUT", {"new_name": "!!!"}),
        ("sentence/el/{sentence}/rename", "PUT", {"new_text": "!!!"}),
        ("sourcefile/el/generate", "POST", {"sourcedir_path": "!!!"}),
    ],
)
def test_names_that_make_no_address_are_refused(
    client, items, sign_in, path, method, body
):
    sign_in(is_admin=True)
    path = path.format(sentence=items["sentence"].slug)
    response = client.open(f"/api/lang/{path}", method=method, json=body)
    assert response.status_code == 400
    assert "at least one letter or number" in response.get_json()["error"]


def test_anyone_can_add_the_first_recording_to_a_file(client, items, sign_in, elevenlabs):
    sign_in()
    set_creator(items["sourcefile"], SOMEONE_ELSE)
    Sourcefile.update(audio_data=None).execute()
    response = call(client, sourcefile_api.generate_sourcefile_audio_api, items)
    assert response.status_code == 204
    assert row(items["sourcefile"])["audio_data"]


@pytest.mark.parametrize("creator", [ME, None])
def test_pages_are_told_who_added_an_item(client, items, creator):
    for item in items.values():
        set_creator(item, creator)
    Lemma.update(is_complete=True).execute()
    language = TEST_TARGET_LANGUAGE_CODE

    def get(path):
        response = client.get(f"/api/lang/{path}")
        assert response.status_code == 200, (path, response.data)
        return response.get_json()

    lemma, wordform = items["lemma"].lemma, items["wordform"].wordform
    phrase, sentence = items["phrase"].slug, items["sentence"].slug
    folder = get(f"sourcedir/{language}/{items['sourcedir'].slug}")
    assert [
        get(f"lemma/{language}/lemma/{lemma}/metadata")["created_by_id"],
        get(f"word/{language}/wordform/{wordform}")["data"]["created_by_id"],
        get(f"phrase/{language}/detail/{phrase}")["created_by_id"],
        get(f"sentence/{language}/{sentence}")["sentence"]["created_by_id"],
        folder["sourcedir"]["created_by_id"],
        folder["sourcefiles"][0]["created_by_id"],
    ] == [creator] * 6


def test_processing_a_file_keeps_existing_words_and_phrases(
    fixture_for_testing_db, monkeypatch
):
    """Words and phrases are shared, so a file that also uses one mustn't rewrite its entry."""
    db = fixture_for_testing_db
    lemma = create_test_lemma(db, **SAMPLE_LEMMA_DATA)
    other_lemma = create_test_lemma(db, lemma="other")
    wordform = create_test_wordform(
        db, lemma, wordform="καλή", inflection_type=None, translations=["good"]
    )
    phrase = create_test_phrase(db, etymology="")
    sourcefile = create_test_sourcefile(db)
    word = {
        "wordform": "καλή",
        "lemma": other_lemma.lemma,
        "part_of_speech": "verb",
        "translations": ["wrong"],
        "inflection_type": "feminine",
        "centrality": 0.5,
    }
    same_lemma = {**word, "wordform": "καλό", "lemma": lemma.lemma}
    new_phrase = {
        **SAMPLE_PHRASE_DATA,
        "translations": ["wrong"],
        "usage_notes": "wrong",
        "etymology": "filled in",
    }
    monkeypatch.setattr(
        sourcefile_utils,
        "extract_tricky_words",
        lambda *args, **kwargs: ({"wordforms": [word, same_lemma]}, {}),
    )
    monkeypatch.setattr(
        vocab_llm_utils,
        "extract_phrases_from_text",
        lambda *args, **kwargs: ({"phrases": [new_phrase]}, {}),
    )
    link = SourcefilePhrase.create(
        sourcefile=sourcefile, phrase=phrase, centrality=0.1, ordering=7
    )
    link_before = row(link)
    lemma_before, phrase_before = row(lemma), row(phrase)
    wordform_before = row(wordform)

    sourcefile_utils.ensure_tricky_wordforms(sourcefile, "B1", 5)
    sourcefile_utils.ensure_tricky_phrases(sourcefile, "B1", 5)

    assert row(lemma) == lemma_before
    assert row(link) == link_before
    wordform_after, phrase_after = row(wordform), row(phrase)
    # Only what was missing has been added
    assert wordform_after.pop("inflection_type") == "feminine"
    assert phrase_after.pop("etymology") == "filled in"
    for before, after in (
        (wordform_before, wordform_after),
        (phrase_before, phrase_after),
    ):
        after.pop("updated_at")
        assert after == {key: before[key] for key in after}
    assert Wordform.get(wordform="καλό").lemma_entry == lemma
    assert sourcefile.wordform_entries.count() == 2
    assert sourcefile.phrase_entries.count() == 1


def test_searching_for_a_new_wordform_keeps_its_existing_lemma(fixture_for_testing_db):
    lemma = create_test_lemma(fixture_for_testing_db, **SAMPLE_LEMMA_DATA)
    before = row(lemma)
    wordform, created = Wordform.get_or_create_from_metadata(
        wordform="καλή",
        target_language_code=TEST_TARGET_LANGUAGE_CODE,
        metadata={
            "lemma": lemma.lemma,
            "wordform": "καλή",
            "part_of_speech": "verb",
            "translations": ["wrong"],
            "inflection_type": "feminine",
            "possible_misspellings": None,
        },
    )
    assert created and wordform.lemma_entry == lemma
    assert row(lemma) == before
    assert not wordform.is_lemma


def test_generating_a_sentence_again_keeps_its_translation(fixture_for_testing_db):
    kwargs = {"target_language_code": TEST_TARGET_LANGUAGE_CODE, "sentence": "Γεια"}
    first, _ = generate_sentence(
        **kwargs, translation="Hello", generation_metadata={"order_index": 1}
    )
    again, metadata = generate_sentence(
        **kwargs,
        translation="wrong",
        language_level="A1",
        generation_metadata={"order_index": 2},
    )
    assert again.id == first.id
    assert metadata["translation"] == "Hello"
    saved = Sentence.get_by_id(first.id)
    assert (saved.translation, saved.language_level) == ("Hello", "A1")
    assert saved.generation_metadata == {"order_index": 1}


def test_unignoring_a_lemma(client, items, sign_in):
    sign_in()
    lemma = items["lemma"]
    url = f"/api/lang/lemma/{TEST_TARGET_LANGUAGE_CODE}/{lemma.lemma}"
    assert client.post(f"{url}/ignore").status_code == 200
    assert UserLemma.get(lemma=lemma).ignored_dt
    assert client.post(f"{url}/unignore").status_code == 200
    assert UserLemma.get(lemma=lemma).ignored_dt is None


def test_a_finished_lemma_is_not_rewritten(client, items, sign_in, monkeypatch):
    sign_in()
    lemma = items["lemma"]
    Lemma.update(is_complete=True, created_by=SOMEONE_ELSE).execute()
    before = row(lemma)
    generated = {"translations": ["wrong"], "etymology": "wrong"}
    monkeypatch.setattr(
        vocab_llm_utils, "generate_gpt_from_template", lambda **kwargs: (generated, {})
    )
    # Another way of writing the same language
    response = client.get(f"/api/lang/lemma/EL/lemma/{lemma.lemma}/metadata")
    assert response.status_code == 500
    assert not Lemma.select().where(Lemma.target_language_code == "EL").exists()
    vocab_llm_utils.metadata_for_lemma_full(lemma.lemma, get_language_name("el"))
    Lemma.save_generated(lemma.lemma, "el", generated)
    assert row(lemma) == before


def test_finishing_a_lemma_saves_only_what_belongs_in_it(items, monkeypatch):
    lemma = items["lemma"]
    set_creator(lemma, SOMEONE_ELSE)
    generated = {
        "etymology": "from somewhere",
        "created_by": ME,
        "created_by_id": ME,
        "id": lemma.id + 1000,
        "target_language_code": "fr",
        "is_complete": False,
    }
    monkeypatch.setattr(
        vocab_llm_utils, "generate_gpt_from_template", lambda **kwargs: (generated, {})
    )
    sourcefile_utils.complete_lemma_metadata(lemma)
    after = row(lemma)
    assert str(after["created_by"]) == SOMEONE_ELSE
    assert after["target_language_code"] == "el"
    assert after["etymology"] == "from somewhere"
    assert after["is_complete"] is True


@pytest.mark.parametrize("blank", ["", "  "])
def test_a_blank_answer_does_not_replace_what_is_there(fixture_for_testing_db, blank):
    lemma = create_test_lemma(
        fixture_for_testing_db, translations=["good"], part_of_speech="adjective"
    )
    answer = {
        "translations": [blank] if blank else [],
        "part_of_speech": blank or "unknown",
        "etymology": "",
        "cultural_context": "formal",
    }
    saved = Lemma.save_generated(lemma.lemma, "el", answer)
    assert (saved.translations, saved.part_of_speech) == (["good"], "adjective")
    assert (saved.etymology, saved.cultural_context) == ("", "formal")


def test_finishing_a_lemma_keeps_what_it_has(fixture_for_testing_db):
    lemma = create_test_lemma(
        fixture_for_testing_db, translations=["good"], part_of_speech="unknown"
    )
    answer = {"translations": ["nice"], "part_of_speech": "verb"}
    saved = Lemma.save_generated(lemma.lemma, "el", answer)
    assert (saved.translations, saved.part_of_speech) == (["good"], "verb")
    assert saved.is_complete


def test_unknown_can_be_a_real_translation(fixture_for_testing_db):
    lemma = create_test_lemma(fixture_for_testing_db, translations=["unknown"])
    Lemma.create_or_fill(
        lookup={"lemma": lemma.lemma, "target_language_code": "el"},
        values={"translations": ["stranger"]},
    )
    assert row(lemma)["translations"] == ["unknown"]


@pytest.mark.parametrize(
    "view", [sourcedir_api.delete_sourcedir_api, sourcedir_api.update_sourcedir_language_api]
)
def test_the_folder_is_locked_while_its_files_are_checked(
    client, items, sign_in, monkeypatch, view
):
    sign_in()
    folder = items["empty_dir"]
    set_creator(folder, ME)
    check = sourcedir_api.may_change
    blocked = []

    def check_while_somebody_adds_a_file(item):
        with psycopg2.connect(DATABASE_URL.get_secret_value()) as other, other.cursor() as c:
            c.execute("SET lock_timeout = '200ms'")
            try:
                c.execute(
                    "UPDATE sourcefile SET sourcedir_id = %s WHERE id = %s",
                    (folder.id, items["sourcefile"].id),
                )
            except psycopg2.errors.LockNotAvailable:
                blocked.append(item)
        return check(item)

    monkeypatch.setattr(sourcedir_api, "may_change", check_while_somebody_adds_a_file)
    assert call(client, view, items).status_code == 204
    assert blocked


@pytest.mark.parametrize("field", ["text_target", "text_english"])
def test_text_that_arrived_meanwhile_is_kept(items, monkeypatch, field):
    sourcefile = items["sourcefile"]
    text = {"text_target": "κείμενο", "text_english": "", field: ""}
    Sourcefile.update(**text, metadata={}).execute()

    def slow(*args, **kwargs):
        Sourcefile.update({field: "theirs", "metadata": {"theirs": True}}).execute()
        return "mine", {"mine": True}

    monkeypatch.setattr(sourcefile_utils, "get_text_from_sourcefile", slow)
    monkeypatch.setattr(sourcefile_utils, "translate_to_english", slow)
    loaded = Sourcefile.get_by_id(sourcefile.id)
    if field == "text_target":
        entry = sourcefile_utils.ensure_text_extracted(loaded)
    else:
        entry = sourcefile_utils.ensure_translation(loaded)
    saved = row(sourcefile)
    assert getattr(entry, field) == saved[field] == "theirs"
    assert saved["metadata"] == {"theirs": True}


def test_filling_in_the_same_entry_at_once(fixture_for_testing_db):
    """The second waits for the first, then adds only what is still missing."""
    db = fixture_for_testing_db
    phrase = create_test_phrase(db, etymology="", usage_notes="")

    def fill_in():
        with db.connection_context():
            Phrase.create_or_fill(
                lookup={
                    "canonical_form": phrase.canonical_form,
                    "target_language_code": "el",
                },
                values={"etymology": "second", "usage_notes": "second"},
            )

    second = threading.Thread(target=fill_in)
    with db.atomic():
        Phrase.update(etymology="first").execute()
        second.start()
        second.join(timeout=0.5)
        assert second.is_alive()
    second.join(timeout=10)
    saved = row(phrase)
    assert (saved["etymology"], saved["usage_notes"]) == ("first", "second")


def is_locked(folder):
    """Whether another connection would have to wait to add a file to this folder."""
    connection = psycopg2.connect(DATABASE_URL.get_secret_value())
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT 1 FROM sourcedir WHERE id = %s FOR UPDATE NOWAIT", (folder.id,)
            )
    except psycopg2.errors.LockNotAvailable:
        return True
    finally:
        connection.close()
    return False


def somebody_is_waiting():
    """Whether another connection is held up by a lock within a few seconds."""
    connection = psycopg2.connect(DATABASE_URL.get_secret_value())
    connection.autocommit = True
    try:
        with connection.cursor() as cursor:
            for _ in range(60):
                cursor.execute(
                    "SELECT 1 FROM pg_stat_activity WHERE datname = current_database() "
                    "AND wait_event_type = 'Lock'"
                )
                if cursor.fetchone():
                    return True
                time.sleep(0.05)
        return False
    finally:
        connection.close()


def an_answer(name, *phrases):
    examples = [{"phrase": phrase, "translation": name} for phrase in phrases]
    return {"etymology": name, "example_usage": examples}


def examples_of(lemma):
    links = LemmaExampleSentence.select().where(LemmaExampleSentence.lemma == lemma)
    return [link.sentence.sentence for link in links.order_by(LemmaExampleSentence.id)]


def test_only_one_of_two_answers_for_a_lemma_is_used(items):
    lemma = items["lemma"]
    db = Lemma._meta.database

    def finish():
        with db.connection_context():
            Lemma.save_generated(lemma.lemma, "el", an_answer("second", "Ένα", "Δύο"))

    with ThreadPoolExecutor() as pool:
        with db.atomic():
            Lemma.save_generated(lemma.lemma, "el", an_answer("first", "Τρία", "Ένα"))
            second = pool.submit(finish)
            assert somebody_is_waiting()
        second.result(timeout=10)
    assert row(lemma)["etymology"] == "first"
    assert examples_of(lemma) == ["Τρία", "Ένα"]


def test_an_answer_that_arrives_second_adds_no_examples(items, monkeypatch):
    lemma = items["lemma"]

    def slow_answer(**kwargs):
        Lemma.update(is_complete=True, etymology="first").execute()
        return an_answer("second", "Ένα"), {}

    monkeypatch.setattr(vocab_llm_utils, "generate_gpt_from_template", slow_answer)
    finished = sourcefile_utils.complete_lemma_metadata(lemma)
    assert finished.etymology == "first"
    assert examples_of(lemma) == []


def test_an_example_whose_address_is_taken_is_left_out(items):
    lemma = items["lemma"]
    Lemma.save_generated(lemma.lemma, "el", an_answer("x", "Γεια σου", "Γεια σου!", "Ένα"))
    assert row(lemma)["is_complete"]
    assert examples_of(lemma) == ["Γεια σου", "Ένα"]


@pytest.mark.parametrize("finish", ["lemma/{}/metadata", "{}/complete_metadata"])
def test_a_lemma_deleted_meanwhile_stays_deleted(
    client, items, sign_in, monkeypatch, finish
):
    sign_in()
    lemma = items["lemma"]

    def slow_answer(**kwargs):
        Lemma.delete().where(Lemma.id == lemma.id).execute()
        return an_answer("x", "Ένα"), {}

    monkeypatch.setattr(vocab_llm_utils, "generate_gpt_from_template", slow_answer)
    method = "GET" if finish.startswith("lemma") else "POST"
    url = f"/api/lang/lemma/el/{finish.format(lemma.lemma)}"
    assert client.open(url, method=method).status_code == 404
    assert not Lemma.select().where(Lemma.lemma == lemma.lemma).exists()


def test_examples_are_saved_in_the_order_of_their_addresses(items, monkeypatch):
    """Two lemmas saving the same addresses in different orders would block each other."""
    lemma, saved = items["lemma"], []
    save = Sentence.create_or_fill

    def note_the_order(lookup, values):
        saved.append(lookup["sentence"])
        return save(lookup=lookup, values=values)

    monkeypatch.setattr(Sentence, "create_or_fill", note_the_order)
    Lemma.save_generated(lemma.lemma, "el", an_answer("x", "a casa!", "Basta."))
    Lemma.update(is_complete=False).execute()
    Lemma.save_generated(lemma.lemma, "el", an_answer("x", "Basta.", "A casa."))
    assert saved == ["a casa!", "Basta.", "A casa.", "Basta."]


def test_an_answer_survives_a_deadlock_with_a_rename(items, monkeypatch):
    """The rename holds the second example and needs the address of the first."""
    lemma = items["lemma"]
    Sentence.create(target_language_code="el", sentence="Βήτα", translation="Beta")
    answers = []

    def answer_once(**kwargs):
        answers.append(an_answer("x", "Άλφα", "Βήτα"))
        return answers[-1], {}

    monkeypatch.setattr(vocab_llm_utils, "generate_gpt_from_template", answer_once)
    save = Sentence.create_or_fill
    renames = []

    def rename():
        connection = psycopg2.connect(DATABASE_URL.get_secret_value())
        try:
            with connection, connection.cursor() as cursor:
                # So that it's always the answer that Postgres stops
                cursor.execute("SET deadlock_timeout = '20s'")
                cursor.execute(
                    "UPDATE sentence SET sentence = 'Άλφα', slug = 'alpha' "
                    "WHERE sentence = 'Βήτα'"
                )
        finally:
            connection.close()

    with ThreadPoolExecutor() as pool:

        def rename_after_the_first(lookup, values):
            saved = save(lookup=lookup, values=values)
            if not renames:
                renames.append(pool.submit(rename))
                assert somebody_is_waiting()
            return saved

        monkeypatch.setattr(Sentence, "create_or_fill", rename_after_the_first)
        vocab_llm_utils.metadata_for_lemma_full(
            lemma.lemma, get_language_name("el"), lemma_id=lemma.id
        )
        renames[0].result(timeout=10)
    assert len(answers) == 1
    assert row(lemma)["is_complete"] and row(lemma)["etymology"] == "x"
    assert examples_of(lemma) == ["Άλφα", "Βήτα"]


@pytest.mark.parametrize(
    "cause, tries", [(DeadlockDetected(), 3), (QueryCanceled(), 1), (None, 1)]
)
def test_only_a_deadlock_is_tried_again_and_only_twice(
    items, monkeypatch, cause, tries
):
    lemma = items["lemma"]
    before = row(lemma)
    attempts = []

    def fail(*args):
        attempts.append(1)
        raise OperationalError(*([cause] if cause else []), "stopped")

    monkeypatch.setattr(Lemma, "_add_examples", fail)
    with pytest.raises(OperationalError):
        Lemma.save_generated(lemma.lemma, "el", an_answer("x", "Ένα"))
    assert len(attempts) == tries
    assert row(lemma) == before


def test_a_learn_sentence_survives_a_deadlock(items, monkeypatch):
    link = SentenceLemma.get_or_create
    attempts = []

    def stopped_at_the_second(**kwargs):
        attempts.append(1)
        if len(attempts) == 2:
            raise OperationalError(DeadlockDetected(), "stopped")
        return link(**kwargs)

    monkeypatch.setattr(SentenceLemma, "get_or_create", stopped_at_the_second)
    lemmas = [items["lemma"].lemma, "άλλο"]
    sentence, _ = generate_sentence("el", "Άλφα", "Alpha", lemmas)
    assert sorted(sentence.lemma_words) == sorted(lemmas)
    assert Sentence.select().where(Sentence.sentence == "Άλφα").count() == 1


@pytest.mark.parametrize("new_text", ["Γεια σου", "Γεια σου!"])
def test_a_sentence_cannot_be_renamed_to_an_existing_one(
    client, items, sign_in, new_text
):
    sign_in(is_admin=True)
    Sentence.create(target_language_code="el", sentence="Γεια σου", translation="Hi")
    before = row(items["sentence"])
    response = client.put(
        f"/api/lang/sentence/el/{items['sentence'].slug}/rename",
        json={"new_text": new_text},
    )
    assert response.status_code == 409
    assert "already" in response.get_json()["error"]
    assert row(items["sentence"]) == before


@pytest.mark.parametrize("action", ["rename", "move"])
def test_a_file_cannot_take_the_address_of_another(client, items, sign_in, action):
    sign_in(is_admin=True)
    file, folder = items["sourcefile"], items["sourcedir"]
    target = folder if action == "rename" else items["empty_dir"]
    Sourcefile.update(filename="ciao.txt", slug="ciao-txt").where(
        Sourcefile.id == file.id
    ).execute()
    taken = "other.txt" if action == "rename" else "ciao!.txt"
    create_test_sourcefile(Sourcefile._meta.database, target, filename=taken)
    before = row(file)
    url = f"/api/lang/sourcefile/el/{folder.slug}/ciao-txt"
    if action == "rename":
        response = client.put(f"{url}/rename", json={"new_name": "other!.txt"})
    else:
        response = client.put(
            f"{url}/move", json={"new_sourcedir_slug": target.slug}
        )
    assert response.status_code == 409
    assert row(file) == before


def test_the_folder_is_locked_while_a_file_is_renamed(
    client, items, sign_in, monkeypatch
):
    sign_in(is_admin=True)
    blocked = []

    def check(*args):
        blocked.append(is_locked(items["sourcedir"]))
        return False

    monkeypatch.setattr(sourcefile_api, "name_is_taken", check)
    response = call(client, sourcefile_api.rename_sourcefile_api, items)
    assert response.status_code == 200
    assert blocked == [True]


@pytest.mark.parametrize("meanwhile", ["moved", "renamed"])
def test_a_file_that_somebody_else_has_just_changed(
    client, items, sign_in, monkeypatch, meanwhile
):
    """A rename must not take a name in the new folder, which nobody has locked for it."""
    sign_in(is_admin=True)
    file, folder, target = items["sourcefile"], items["sourcedir"], items["empty_dir"]
    lock = sourcefile_api.lock_sourcedir

    def change_first(sourcedir):
        with psycopg2.connect(DATABASE_URL.get_secret_value()) as other, other.cursor() as c:
            if meanwhile == "moved":
                c.execute("UPDATE sourcefile SET sourcedir_id = %s", (target.id,))
            else:
                c.execute("UPDATE sourcefile SET filename = 'new.txt', slug = 'new-txt'")
        return lock(sourcedir)

    monkeypatch.setattr(sourcefile_api, "lock_sourcedir", change_first)
    before = row(file)
    url = f"/api/lang/sourcefile/el/{folder.slug}/{file.slug}"
    if meanwhile == "moved":
        response = client.put(f"{url}/rename", json={"new_name": "mine"})
        assert response.status_code == 404
        assert row(file) == {**before, "sourcedir": target.id}
    else:
        response = client.put(f"{url}/move", json={"new_sourcedir_slug": target.slug})
        assert response.status_code == 200
        assert response.get_json()["new_sourcefile_slug"] == "new-txt"
        assert (row(file)["slug"], row(file)["sourcedir"]) == ("new-txt", target.id)


def test_a_rename_locks_the_files_own_folder(client, items, sign_in, monkeypatch):
    """Even if another folder has just been given that folder's old address."""
    sign_in(is_admin=True)
    folder, other = items["sourcedir"], items["empty_dir"]
    url = f"/api/lang/sourcefile/el/{folder.slug}/{items['sourcefile'].slug}/rename"
    find, blocked = sourcefile_api._get_sourcefile_entry, []

    def find_then_swap(*args, **kwargs):
        found = find(*args, **kwargs)
        Sourcedir.update(slug="renamed").where(Sourcedir.id == folder.id).execute()
        Sourcedir.update(slug=folder.slug).where(Sourcedir.id == other.id).execute()
        return found

    def check(*args):
        blocked.append(is_locked(folder))
        return False

    monkeypatch.setattr(sourcefile_api, "_get_sourcefile_entry", find_then_swap)
    monkeypatch.setattr(sourcefile_api, "name_is_taken", check)
    assert client.put(url, json={"new_name": "mine"}).status_code == 200
    assert blocked == [True]


def test_a_generated_file_gets_a_free_address(client, items, sign_in, monkeypatch):
    """The name is chosen while its folder is locked, or the paid text could be lost."""
    sign_in()
    folder, generate = items["empty_dir"], sourcefile_api.gen_sf
    now = datetime(2026, 1, 2, 3, 4, 5)
    monkeypatch.setattr(sourcefile_api, "datetime", Mock(now=lambda: now))
    for taken in ("Ciao!.txt", "Ciao [260102_030405].txt"):
        create_test_sourcefile(Sourcefile._meta.database, folder, filename=taken)
    monkeypatch.setattr(generate, "get_or_create_ai_sourcedir", lambda *args: folder)
    monkeypatch.setattr(generate, "generate_content", lambda **kwargs: ("Γεια", []))
    name_is_taken, blocked = sourcefile_api.name_is_taken, []

    def check(*args):
        blocked.append(is_locked(folder))
        return name_is_taken(*args)

    monkeypatch.setattr(sourcefile_api, "name_is_taken", check)
    response = client.post(
        "/api/lang/sourcefile/el/generate",
        json={"title": "Ciao", "language_level": "B1", "sourcedir_path": folder.path},
    )
    assert response.status_code == 200, response.data
    assert blocked and all(blocked)
    generated = Sourcefile.get(Sourcefile.text_target == "Γεια")
    assert generated.filename == "Ciao [260102_030405] 2.txt"


def test_a_file_can_be_renamed_to_a_name_with_its_own_address(client, items, sign_in):
    sign_in(is_admin=True)
    Sourcefile.update(filename="ciao.txt", slug="ciao-txt").execute()
    response = client.put(
        f"/api/lang/sourcefile/el/{items['sourcedir'].slug}/ciao-txt/rename",
        json={"new_name": "ciao!.txt"},
    )
    assert response.status_code == 200
    assert row(items["sourcefile"])["filename"] == "ciao!.txt"


@pytest.mark.parametrize("batch", ["process_individual", "learn"])
def test_a_batch_leaves_out_a_lemma_deleted_meanwhile(
    client, items, sign_in, monkeypatch, batch
):
    sign_in()
    sourcefile = items["sourcefile"]
    for name in ("ένα", "δύο"):
        lemma = Lemma.create(lemma=name, target_language_code="el")
        wordform = Wordform.create(
            wordform=name, target_language_code="el", lemma_entry=lemma
        )
        SourcefileWordform.create(sourcefile=sourcefile, wordform=wordform)
    finished = []

    def slow_answer(context_d, **kwargs):
        # Somebody deletes all the others while the first is being answered
        finished.append(context_d["lemma"])
        Lemma.delete().where(Lemma.lemma != context_d["lemma"]).execute()
        return an_answer("x"), {}

    monkeypatch.setattr(vocab_llm_utils, "generate_gpt_from_template", slow_answer)
    monkeypatch.setattr(sourcefile_api.time, "sleep", lambda seconds: None)
    folder, file = items["sourcedir"].slug, sourcefile.slug
    if batch == "learn":
        response = client.get(f"/api/lang/learn/sourcefile/el/{folder}/{file}/summary")
        listed = [entry["lemma"] for entry in response.get_json()["lemmas"]]
    else:
        response = client.post(
            f"/api/lang/sourcefile/el/{folder}/{file}/process_individual"
        )
        assert response.get_json()["failed"] == []
        listed = response.get_json()["processed"]
    assert response.status_code == 200
    assert listed == finished == [lemma.lemma for lemma in Lemma.select()]


def test_learn_leaves_out_a_lemma_deleted_just_after_listing(
    client, items, sign_in, monkeypatch
):
    sign_in()
    Lemma.update(is_complete=True).execute()
    lemma = items["lemma"].lemma
    monkeypatch.setattr(
        learn_api, "get_sourcefile_lemmas", lambda *args: ["deleted", lemma]
    )
    monkeypatch.setattr(
        vocab_llm_utils,
        "generate_gpt_from_template",
        lambda **kwargs: (an_answer("x"), {}),
    )
    folder, file = items["sourcedir"].slug, items["sourcefile"].slug
    response = client.get(f"/api/lang/learn/sourcefile/el/{folder}/{file}/summary")
    assert [entry["lemma"] for entry in response.get_json()["lemmas"]] == [lemma]
    assert not Lemma.select().where(Lemma.lemma == "deleted").exists()


@pytest.mark.parametrize("change", ["language", "delete"])
@pytest.mark.parametrize(
    "path, method, request_args",
    [
        (
            "sourcefile/el/{folder}/{file}/move",
            "PUT",
            {"json": {"new_sourcedir_slug": "empty-dir"}},
        ),
        (
            "sourcefile/el/empty-dir/create_from_text",
            "POST",
            {"json": {"title": "new", "text_target": "Γεια"}},
        ),
        (
            "sourcefile/el/empty-dir/youtube",
            "POST",
            {"json": {"youtube_url": "https://example.com"}},
        ),
        ("sourcedir/el/empty-dir/upload", "POST", {}),
    ],
    ids=["move", "text", "youtube", "upload"],
)
def test_no_file_goes_into_a_folder_that_has_just_changed(
    client, items, sign_in, monkeypatch, path, method, request_args, change
):
    sign_in()
    folder = items["empty_dir"]
    set_creator(items["sourcefile"], ME)
    monkeypatch.setattr(
        sourcefile_api, "download_audio", lambda url: (b"x", {"video_title": "new"})
    )
    if not request_args:
        file = (io.BytesIO("Γεια".encode()), "new.txt")
        request_args = {"data": {"files[]": file}}
    path = path.format(folder=items["sourcedir"].slug, file=items["sourcefile"].slug)

    # Somebody else's change, saved only once our request is under way
    other = psycopg2.connect(DATABASE_URL.get_secret_value())
    with other.cursor() as cursor:
        if change == "language":
            cursor.execute(
                "UPDATE sourcedir SET target_language_code = 'fr' WHERE id = %s",
                (folder.id,),
            )
        else:
            cursor.execute("DELETE FROM sourcedir WHERE id = %s", (folder.id,))

    def commit_once_the_request_waits():
        waiting = somebody_is_waiting()
        other.commit()
        return waiting

    with ThreadPoolExecutor() as pool:
        waited = pool.submit(commit_once_the_request_waits)
        response = client.open(f"/api/lang/{path}", method=method, **request_args)
        assert waited.result(timeout=10)
    other.close()
    assert response.status_code == 404, response.data
    assert not Sourcefile.select().where(Sourcefile.sourcedir == folder.id).exists()


@pytest.fixture
def without_old_sentence_indexes(items):
    """Migration 048 meant to drop these, so that different texts can share a sentence."""
    db = Sentence._meta.database
    old = db.execute_sql(
        "SELECT indexname, indexdef FROM pg_indexes WHERE indexname IN "
        "('sentence_sentence_language_code', 'sentence_slug_language_code_idx')"
    ).fetchall()
    for name, _ in old:
        db.execute_sql(f"DROP INDEX {name}")
    yield
    Sentence.delete().execute()
    for _, definition in old:
        db.execute_sql(definition)


@pytest.mark.usefixtures("without_old_sentence_indexes")
@pytest.mark.parametrize("action", ["delete", "rename"])
def test_sentences_with_the_same_address(client, items, sign_in, action):
    sign_in()
    theirs, mine = (
        Sentence.create(
            target_language_code="el",
            sentence="Ίδια",
            translation="Same",
            created_by=creator,
            **source,
        )
        for creator, source in (
            (SOMEONE_ELSE, {"sourcefile": items["sourcefile"]}),
            (ME, {"sourcedir": items["sourcedir"]}),
        )
    )
    assert theirs.slug == mine.slug
    url, method, body = f"/api/lang/sentence/el/{mine.slug}", "DELETE", None
    if action == "rename":
        url, method, body = f"{url}/rename", "PUT", {"new_text": "Νέα"}
    before = row(theirs), row(mine)

    def send(**query):
        return client.open(url, method=method, json=body, query_string=query).status_code

    assert send() == 409
    assert send(id=theirs.id) == 403
    assert send(id=items["sentence"].id) == send(id="x") == 404
    assert (row(theirs), row(mine)) == before
    assert send(id=mine.id) in (200, 204)
    assert row(theirs) == before[0]
    assert row(mine) != before[1]


def test_a_word_form_with_separate_accents_is_found(fixture_for_testing_db):
    wordform = Wordform.create(wordform="καλή", target_language_code="el")
    separate = unicodedata.normalize("NFD", "καλή")
    assert separate != wordform.wordform
    found, created = Wordform.get_or_create_from_metadata(separate, "el", {})
    assert not created and found == wordform


def test_recording_a_words_examples_leaves_other_languages_alone(items, monkeypatch):
    lemma = items["lemma"]
    french = Lemma.create(lemma=lemma.lemma, target_language_code="fr")
    Lemma.update(is_complete=True).execute()
    sentences = {
        code: Sentence.create(
            target_language_code=code, sentence=f"Test {code}", translation="x"
        )
        for code in ("el", "fr")
    }
    SentenceLemma.delete().execute()
    SentenceLemma.create(lemma=lemma, sentence=sentences["el"])
    SentenceLemma.create(lemma=french, sentence=sentences["fr"])
    recorded = []
    monkeypatch.setattr(sourcefile_api, "ensure_sentence_audio_variants", recorded.append)
    monkeypatch.setattr(sourcefile_api.time, "sleep", lambda seconds: None)
    sourcefile_api._process_individual_lemma(lemma.lemma, "el", lemma.id)
    assert recorded == [sentences["el"]]
