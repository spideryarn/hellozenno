"""Only the person who added something, or an admin, may delete, rename or move it."""

from datetime import datetime
from uuid import uuid4

import pytest

from db_models import (
    AuthUser,
    Lemma,
    LemmaAudio,
    Profile,
    Sentence,
    Sourcefile,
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
from utils.sentence_utils import generate_sentence
from utils.url_registry import endpoint_for
from views import (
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

# Anyone signed in can change these
OPEN_TO_ALL = {
    "sourcedir_api.update_sourcedir_description_api",
    "sourcefile_api.update_sourcefile_description_api",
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
        if rule.methods & {"DELETE", "PUT", "PATCH"} or "delete" in rule.rule
    }
    assert editing <= {endpoint_for(view) for view in ACTIONS} | OPEN_TO_ALL


def test_a_folder_with_files_cannot_be_deleted_even_by_an_admin(client, items, sign_in):
    sign_in(is_admin=True)
    items["empty_dir"] = items["sourcedir"]
    response = call(client, sourcedir_api.delete_sourcedir_api, items)
    assert response.status_code == 400
    assert response.get_json()["message"] == "Cannot delete directory that contains files"
    assert row(items["sourcefile"])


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
    lemma_before, phrase_before = row(lemma), row(phrase)
    wordform_before = row(wordform)

    sourcefile_utils.ensure_tricky_wordforms(sourcefile, "B1", 5)
    sourcefile_utils.ensure_tricky_phrases(sourcefile, "B1", 5)

    assert row(lemma) == lemma_before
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
            "part_of_speech": "verb",
            "translations": ["wrong"],
        },
    )
    assert created and wordform.lemma_entry == lemma
    assert row(lemma) == before


def test_generating_a_sentence_again_keeps_its_translation(fixture_for_testing_db):
    kwargs = {"target_language_code": TEST_TARGET_LANGUAGE_CODE, "sentence": "Γεια"}
    first, _ = generate_sentence(**kwargs, translation="Hello")
    again, _ = generate_sentence(**kwargs, translation="wrong", language_level="A1")
    assert again.id == first.id
    saved = Sentence.get_by_id(first.id)
    assert (saved.translation, saved.language_level) == ("Hello", "A1")


def test_unignoring_a_lemma(client, items, sign_in):
    sign_in()
    lemma = items["lemma"]
    url = f"/api/lang/lemma/{TEST_TARGET_LANGUAGE_CODE}/{lemma.lemma}"
    assert client.post(f"{url}/ignore").status_code == 200
    assert UserLemma.get(lemma=lemma).ignored_dt
    assert client.post(f"{url}/unignore").status_code == 200
    assert UserLemma.get(lemma=lemma).ignored_dt is None
