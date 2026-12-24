"""Different texts can contain the same sentence, or two with the same address (slug)."""

import json
import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest
from peewee import IntegrityError, InternalError

from db_models import LemmaExampleSentence, Sentence, SentenceAudio, Sourcefile
from tests.backend.test_item_ownership import somebody_is_waiting
from tests.backend.test_migrations import MIGRATIONS_DIR, fresh_db  # noqa: F401
from tests.fixtures_for_tests import create_test_lemma, create_test_sourcefile
from utils import audio_utils, sitemap_generator
from utils.migration_router import ReplaySafeRouter
from utils.sentence_utils import generate_sentence
from views import sentence_api

MIGRATION = "052_allow_shared_sentences"


@pytest.fixture
def files(fixture_for_testing_db):
    first = create_test_sourcefile(fixture_for_testing_db)
    second = Sourcefile.create(
        sourcedir=first.sourcedir,
        filename="second.txt",
        text_target="x",
        text_english="",
        metadata={},
        sourcefile_type="text",
    )
    return first, second


def test_two_files_can_have_the_same_learn_sentence(files):
    saved = [
        generate_sentence("el", "Γεια σου", translation, sourcefile_id=file.id)[0]
        for file, translation in zip(files, ("Hi", "Hello"))
    ]
    assert saved[0].id != saved[1].id
    assert [Sentence.get_by_id(s.id).translation for s in saved] == ["Hi", "Hello"]


def test_a_shared_address_always_shows_the_same_sentence(
    client, files, elevenlabs, monkeypatch
):
    in_files = [
        generate_sentence("el", f"Γεια σου{mark}", mark, sourcefile_id=file.id)[0]
        for file, mark in zip(files, ("!", "?"))
    ]
    slug = in_files[0].slug
    assert in_files[1].slug == slug

    def shown():
        page = client.get(f"/api/lang/sentence/el/{slug}").get_json()["sentence"]["id"]
        card = client.get(f"/api/lang/el/flashcards/sentence/{slug}").get_json()["id"]
        assert page == card
        return page

    # Changing a row can move it in the table, and so in an unordered query
    Sentence.update(language_level="A1").where(Sentence.id == in_files[0].id).execute()
    assert shown() == in_files[0].id
    in_no_file, _ = generate_sentence("el", "Γεια σου", "Hi")
    assert shown() == in_no_file.id

    monkeypatch.setattr(sitemap_generator, "logger", None)
    listed = sitemap_generator.fetch_sentences_for_language("el")
    assert [entry["slug"] for entry in listed] == [slug]

    def recorded(**query):
        SentenceAudio.delete().execute()
        url = f"/api/lang/sentence/el/{slug}/audio/ensure"
        assert client.post(url, query_string={"n": 1, **query}).status_code == 200
        return SentenceAudio.get().sentence_id

    assert recorded(id=in_files[1].id) == in_files[1].id
    assert recorded() == in_no_file.id


def test_finding_a_sentence_uses_an_index(fixture_for_testing_db):
    db = fixture_for_testing_db
    db.execute_sql(
        "INSERT INTO sentence (created_at, updated_at, target_language_code, sentence, "
        "translation, slug, provenance) SELECT now(), now(), 'el', 's ' || n, 'x', "
        "'s-' || n, 'manual' FROM generate_series(1, 5000) n"
    )
    file_id = create_test_sourcefile(db).id
    db.execute_sql(
        "INSERT INTO sentence (created_at, updated_at, target_language_code, sentence, "
        "translation, slug, provenance, sourcefile_id) SELECT now(), now(), 'el', 'f ' || n, "
        "'x', 'f-' || n, 'learn', %s FROM generate_series(1, 5000) n",
        (file_id,),
    )
    db.execute_sql("ANALYZE sentence")
    where = "target_language_code = 'el' AND"
    for condition in (
        f"{where} slug = 's-7'",
        f"{where} sentence = 's 7' AND sourcefile_id IS NULL AND sourcedir_id IS NULL",
        f"{where} sentence = 's 7' AND sourcefile_id = {file_id} AND sourcedir_id IS NULL",
    ):
        plan = db.execute_sql(f"EXPLAIN (FORMAT JSON) SELECT * FROM sentence WHERE {condition}")
        assert "Seq Scan" not in json.dumps(plan.fetchone()[0]), condition


@pytest.mark.parametrize("first_deleted", [0, 1])
def test_deleting_the_files_keeps_their_sentences(
    client, files, fixture_for_testing_db, as_admin, first_deleted
):
    lemmas = [
        create_test_lemma(fixture_for_testing_db, lemma=name) for name in ("ένα", "δύο")
    ]
    for number, (file, lemma) in enumerate(zip(files, lemmas)):
        shared, _ = generate_sentence(
            "el", "Γεια σου", "Hi", ["κοινό", lemma.lemma], sourcefile_id=file.id
        )
        LemmaExampleSentence.create(lemma=lemma, sentence=shared)
        SentenceAudio.create(sentence=shared, audio_data=b"x", metadata={"n": number})
        generate_sentence("el", ["Πώς;", "Πως!"][number], "x", sourcefile_id=file.id)

    for file in (files[first_deleted], files[1 - first_deleted]):
        url = f"/api/lang/sourcefile/el/{file.sourcedir.slug}/{file.slug}"
        assert client.delete(url).status_code == 204

    kept = Sentence.get(sentence="Γεια σου")
    assert sorted(kept.lemma_words) == sorted(["δύο", "κοινό", "ένα"])
    assert {link.lemma for link in kept.lemma_examples} == set(lemmas)
    assert sorted(audio.metadata["n"] for audio in kept.audio_variants) == [0, 1]
    others = Sentence.select().where(Sentence.id != kept.id)
    assert {other.sentence for other in others} == {"Πώς;", "Πως!"}
    assert len({other.slug for other in others}) == 2
    assert not Sentence.select().where(Sentence.sourcefile.is_null(False)).exists()


@pytest.mark.parametrize("own, kept", [("", "Hi"), ("Hello", "Hello")])
def test_a_merged_sentence_only_takes_a_translation_it_lacks(files, own, kept):
    remaining = Sentence.create(
        target_language_code="el", sentence="Γεια σου", translation=own
    )
    generate_sentence("el", "Γεια σου", "Hi", sourcefile_id=files[0].id)
    Sentence.release_from(files[0])
    assert Sentence.get().id == remaining.id
    assert Sentence.get().translation == kept


def test_a_renamed_sentence_loses_its_recordings(client, files, as_admin):
    """They would otherwise go to another sentence with the new text when the file goes."""
    unattached, _ = generate_sentence("el", "Καλημέρα", "x")
    renamed, _ = generate_sentence("el", "Καλησπέρα", "x", sourcefile_id=files[0].id)
    SentenceAudio.create(sentence=renamed, audio_data=b"x", metadata={})
    url = f"/api/lang/sentence/el/{renamed.slug}/rename"
    assert client.put(url, json={"new_text": "Καλησπέρα"}).status_code == 200
    assert SentenceAudio.select().count() == 1
    assert client.put(url, json={"new_text": "Καλημέρα"}).status_code == 200
    file = files[0]
    url = f"/api/lang/sourcefile/el/{file.sourcedir.slug}/{file.slug}"
    assert client.delete(url).status_code == 204
    assert [s.id for s in Sentence.select()] == [unattached.id]
    assert not SentenceAudio.select().exists()


def test_renaming_a_sentence_that_has_just_been_merged(
    client, files, as_admin, monkeypatch
):
    generate_sentence("el", "Γεια σου", "x")
    merged, _ = generate_sentence("el", "Γεια σου", "x", sourcefile_id=files[0].id)

    def merge_meanwhile(sentence):
        Sentence.release_from(files[0])
        return True

    monkeypatch.setattr(sentence_api, "may_change", merge_meanwhile)
    url = f"/api/lang/sentence/el/{merged.slug}/rename?id={merged.id}"
    assert client.put(url, json={"new_text": "Νέο"}).status_code == 404


def test_a_recording_of_the_old_text_is_not_saved(client, files, as_admin, monkeypatch):
    sentence, _ = generate_sentence("el", "Καλησπέρα", "x")
    url = f"/api/lang/sentence/el/{sentence.slug}"

    def slow_recording(**kwargs):
        Sentence.update(sentence="Καλημέρα").execute()
        return b"x"

    monkeypatch.setattr(audio_utils, "ensure_audio_data", slow_recording)
    response = client.post(f"{url}/audio/ensure?n=1")
    assert response.status_code == 400
    assert "was changed" in response.get_json()["message"]
    assert not SentenceAudio.select().exists()


def test_a_recording_cannot_be_added_while_its_sentence_is_merged(files, monkeypatch):
    db = Sentence._meta.database
    generate_sentence("el", "Γεια σου", "x")
    shared, _ = generate_sentence("el", "Γεια σου", "x", sourcefile_id=files[0].id)

    def record():
        with db.connection_context():
            SentenceAudio.create(sentence=shared, audio_data=b"x", metadata={})

    with ThreadPoolExecutor() as pool:
        recordings = []
        move = SentenceAudio.update

        def move_while_somebody_records(**values):
            recordings.append(pool.submit(record))
            assert somebody_is_waiting()
            return move(**values)

        monkeypatch.setattr(SentenceAudio, "update", move_while_somebody_records)
        with db.atomic():
            Sentence.release_from(files[0])
        # It fails, so whoever asked for it is told, rather than vanishing
        with pytest.raises(IntegrityError):
            recordings[0].result(timeout=10)


@pytest.fixture
def before(fresh_db, tmp_path):  # noqa: F811
    """A database as it was before the migration, and a router that can run it."""
    older = tmp_path / "older"
    older.mkdir()
    for path in MIGRATIONS_DIR.glob("[0-9]*.py"):
        if path.stem < MIGRATION:
            shutil.copy(path, older)
    ReplaySafeRouter(fresh_db, migrate_dir=str(older)).run()
    return fresh_db, ReplaySafeRouter(fresh_db, migrate_dir=str(MIGRATIONS_DIR))


def indexes(db):
    found = db.execute_sql(
        "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'sentence'"
    )
    return dict(found.fetchall())


def add(db, text, sourcefile_id):
    db.execute_sql(
        "INSERT INTO sentence (created_at, updated_at, target_language_code, sentence, "
        "translation, slug, provenance, sourcefile_id) "
        "VALUES (now(), now(), 'el', %s, 'x', 'same', 'learn', %s)",
        (text, sourcefile_id),
    )


def test_the_migration_also_drops_the_imported_copy_and_can_be_undone(before):
    db, router = before
    old = indexes(db)
    imported = "idx_17604_sentence_sentence_language_code"
    db.execute_sql(
        f"CREATE UNIQUE INDEX {imported} ON sentence (sentence, target_language_code)"
    )
    router.run(MIGRATION)
    dropped = {"sentence_sentence_language_code", "sentence_slug_language_code_idx"}
    assert set(old) - set(indexes(db)) == dropped
    assert set(indexes(db)) - set(old) == {"sentence_slug_lang_idx"}
    router.rollback()
    assert indexes(db) == old


def test_the_migration_stops_if_sentences_would_still_have_to_be_unique(before):
    db, router = before
    db.execute_sql(
        "CREATE UNIQUE INDEX surprise ON sentence (slug) WHERE sourcefile_id IS NOT NULL"
    )
    db.execute_sql("CREATE UNIQUE INDEX harmless ON sentence (id) INCLUDE (slug)")
    old = indexes(db)
    with pytest.raises(InternalError, match="because of: surprise\n"):
        router.run(MIGRATION)
    assert indexes(db) == old
    assert MIGRATION not in ReplaySafeRouter(db, migrate_dir=str(MIGRATIONS_DIR)).done


def test_it_cannot_be_undone_once_sentences_are_shared(before):
    db, router = before
    router.run(MIGRATION)
    db.execute_sql("SET session_replication_role = replica")  # the files needn't exist
    add(db, "one", 1)
    add(db, "two", 2)
    old = indexes(db)
    with pytest.raises(IntegrityError, match="sentence_slug_language_code_idx"):
        router.rollback()
    assert indexes(db) == old
