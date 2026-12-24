"""A fresh database can be built from the migrations, and matches the models.

The rest of the suite creates its tables from the Peewee models, so nothing else notices when
the migrations stop working, for example because a new peewee-migrate dropped a method they call.

Also, replaying old migrations must not change data: see ReplaySafeRouter.
"""

import shutil
import uuid
from pathlib import Path
from urllib.parse import urlparse

import psycopg2
import pytest
from flask import Flask
from peewee import CharField, DatabaseProxy, IntegrityError, InternalError, Model
from peewee_migrate import Migrator
from psycopg2 import sql

from db_models import Lemma, LemmaAudio, Sourcedir, get_models
from utils import audio_utils
from utils.db_connection import MonitoredPooledPostgresqlExtDatabase
from utils.env_config import DATABASE_URL
from utils.migration_router import ReplaySafeRouter, ReplayTouchedDatabaseError

# Columns the models no longer have, but which the migrations leave behind. 017 converted this one
# rather than dropping it. A new migration that drops it should also remove it from here.
KNOWN_LEFTOVER_COLUMNS = {"sentence.lemma_words"}

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


@pytest.fixture
def fresh_db():
    """An empty database of its own, on the test server, dropped afterwards."""
    url = urlparse(DATABASE_URL.get_secret_value())
    credentials = {
        "user": url.username,
        "password": url.password,
        "host": url.hostname,
        "port": url.port or 5432,
    }
    # A new name each time, so that we only ever drop a database we created
    name = f"hz_migrations_{uuid.uuid4().hex}_test"
    identifier = sql.Identifier(name)

    admin = psycopg2.connect(dbname=url.path.lstrip("/"), **credentials)
    admin.autocommit = True  # CREATE/DROP DATABASE can't run in a transaction
    try:
        with admin.cursor() as cursor:
            cursor.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(identifier)
            )
            # The same class as the app, as replaying used to go wrong because of it
            database = MonitoredPooledPostgresqlExtDatabase(name, **credentials)
            try:
                # Supabase provides this table, and some migrations have foreign keys to it
                database.execute_sql("CREATE SCHEMA auth")
                database.execute_sql("CREATE TABLE auth.users (id UUID PRIMARY KEY)")
                yield database
            finally:
                database.close()
                database.close_all()
                cursor.execute(sql.SQL("DROP DATABASE {}").format(identifier))
    finally:
        admin.close()


def test_migrations_build_a_fresh_database_that_matches_the_models(fresh_db):
    router = ReplaySafeRouter(fresh_db, migrate_dir=str(MIGRATIONS_DIR))
    on_disk = sorted(path.stem for path in MIGRATIONS_DIR.glob("[0-9]*.py"))

    router.run()

    assert on_disk
    assert sorted(router.done) == on_disk

    in_models = {
        f"{model._meta.table_name}.{column}"
        for model in get_models()
        for column in model._meta.columns
    }
    in_database = {
        f"{table}.{column.name}"
        for table in {model._meta.table_name for model in get_models()}
        for column in fresh_db.get_columns(table)
    }
    assert in_models - in_database == set()
    assert in_database - in_models == KNOWN_LEFTOVER_COLUMNS


EMPTY_MIGRATION = """
def migrate(migrator, database, *, fake=False):
    pass


def rollback(migrator, database, *, fake=False):
    pass
"""


@pytest.fixture
def migrations_copy(tmp_path):
    """A copy of the migrations, for tests that add their own."""
    return Path(shutil.copytree(MIGRATIONS_DIR, tmp_path / "migrations"))


@pytest.fixture
def populated_db(fresh_db):
    """A fully migrated database with a row in every table and a value in almost every column."""
    ReplaySafeRouter(fresh_db, migrate_dir=str(MIGRATIONS_DIR)).run()
    user_id = str(uuid.uuid4())
    fresh_db.execute_sql("INSERT INTO auth.users (id) VALUES (%s)", (user_id,))

    def example_value(column: str, data_type: str, max_length: int | None):
        if data_type in ("text", "character varying"):
            # Not what slugify() would make of any other column
            return f"{column} example"[:max_length]
        return {
            "jsonb": '[{"phrase": "a", "translation": "b"}]',
            "json": '{"example": true}',
            "uuid": user_id,
            "boolean": True,
            "bytea": b"example",
            "timestamp without time zone": "2020-01-02 03:04:05",
            "timestamp with time zone": "2020-01-02 03:04:05+00",
        }.get(data_type, 1)

    with fresh_db.atomic():
        # Skip foreign key checks, so that the tables can be filled in any order
        fresh_db.execute_sql("SET LOCAL session_replication_role = replica")
        for table in fresh_db.get_tables():
            if table == "migratehistory":
                continue
            columns = {
                name: example_value(name, data_type, max_length)
                for name, data_type, max_length in fresh_db.execute_sql(
                    "SELECT column_name, data_type, character_maximum_length "
                    "FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = %s",
                    (table,),
                ).fetchall()
            }
            if table == "sentence":
                columns["sourcedir_id"] = None  # can't be set as well as sourcefile_id
            names = ", ".join(f'"{name}"' for name in columns)
            values = ", ".join(["%s"] * len(columns))
            fresh_db.execute_sql(
                f'INSERT INTO "{table}" ({names}) VALUES ({values})',
                tuple(columns.values()),
            )
    return fresh_db


def snapshot(database) -> dict:
    """Every table's columns, indexes and rows. xmin changes even if an update sets the same value."""
    return {
        table: (
            [
                (column.name, column.data_type, column.null)
                for column in database.get_columns(table)
            ],
            sorted(index.sql for index in database.get_indexes(table)),
            database.execute_sql(
                f'SELECT xmin::text, t::text FROM "{table}" t ORDER BY 2'
            ).fetchall(),
        )
        for table in database.get_tables()
        if table != "migratehistory"
    }


def _migrate(database, migrations_dir):
    ReplaySafeRouter(database, migrate_dir=str(migrations_dir)).run()


def _rollback(database, migrations_dir):
    # Record it as applied by hand, so that only the rollback does a replay
    database.execute_sql(
        "INSERT INTO migratehistory (name, migrated_at) VALUES ('999_new', now())"
    )
    ReplaySafeRouter(database, migrate_dir=str(migrations_dir)).rollback()


def _create(database, migrations_dir):
    class BrandNewTable(Model):
        name = CharField()

    ReplaySafeRouter(database, migrate_dir=str(migrations_dir)).create(
        "generated", auto=[BrandNewTable]
    )
    assert list(migrations_dir.glob("*_generated.py"))


@pytest.mark.parametrize("command", [_migrate, _rollback, _create])
def test_replaying_old_migrations_changes_nothing(
    populated_db, migrations_copy, command
):
    (migrations_copy / "999_new.py").write_text(EMPTY_MIGRATION)
    before = snapshot(populated_db)
    assert before and all(rows for _, _, rows in before.values())

    command(populated_db, migrations_copy)

    assert snapshot(populated_db) == before


def test_new_migration_is_applied_and_rolled_back_for_real(
    populated_db, migrations_copy
):
    (migrations_copy / "999_new.py").write_text("""
def migrate(migrator, database, *, fake=False):
    database.execute_sql("UPDATE lemma SET etymology = 'immediate'")
    migrator.sql("ALTER TABLE lemma ADD COLUMN queued INTEGER DEFAULT 7")


def rollback(migrator, database, *, fake=False):
    database.execute_sql("UPDATE lemma SET etymology = 'rolled back'")
    migrator.sql("ALTER TABLE lemma DROP COLUMN queued")
""")

    _migrate(populated_db, migrations_copy)
    router = ReplaySafeRouter(populated_db, migrate_dir=str(migrations_copy))
    assert router.done[-1] == "999_new"
    assert populated_db.execute_sql(
        "SELECT etymology, queued FROM lemma"
    ).fetchall() == [("immediate", 7)]

    router.rollback()
    assert "999_new" not in router.done
    assert populated_db.execute_sql("SELECT etymology FROM lemma").fetchall() == [
        ("rolled back",)
    ]
    assert "queued" not in {c.name for c in populated_db.get_columns("lemma")}


@pytest.fixture
def statements(populated_db):
    """Every statement sent to the database from now on, transactions and reads included."""
    sent = []

    class RecordingCursor(psycopg2.extensions.cursor):
        def execute(self, query, params=None):
            sent.append(query)
            return super().execute(query, params)

    populated_db.close()
    populated_db.close_all()
    populated_db.connect_params["cursor_factory"] = RecordingCursor
    populated_db.execute_sql("SELECT 1")
    assert sent == ["SELECT 1"]
    sent.clear()
    return sent


def _close(database):
    database.close()
    database.close_all()


@pytest.mark.parametrize("connection_open", [True, False])
def test_replaying_every_migration_sends_nothing_to_the_database(
    populated_db, statements, connection_open
):
    router = ReplaySafeRouter(populated_db, migrate_dir=str(MIGRATIONS_DIR))
    migrator = Migrator(populated_db)
    if not connection_open:
        _close(populated_db)

    for name in router.todo:
        router.run_one(name, migrator)
        assert migrator.__ops__ == []

    assert statements == []
    assert populated_db.is_closed() is not connection_open
    # Later migrations use these models for real
    assert list(migrator.orm)
    assert {model._meta.database for model in migrator.orm} == {populated_db}


UPDATE_SQL = "\"UPDATE lemma SET etymology = 'replayed'\""


@pytest.mark.parametrize("connection_open", [True, False])
@pytest.mark.parametrize("proxied", [True, False])
@pytest.mark.parametrize(
    "code",
    [
        # A model that is still bound to the real database
        "def migrate(migrator, database, *, fake=False):\n"
        "    migrator.orm['userlemma'].update(ignored_dt=None).execute()",
        "def migrate(migrator, database, *, fake=False):\n"
        "    list(migrator.orm['userlemma'].select())",
        # Going round execute_sql
        "def migrate(migrator, database, *, fake=False):\n"
        f"    database.connection().cursor().execute({UPDATE_SQL})",
        "def migrate(migrator, database, *, fake=False):\n"
        f"    database.cursor().execute({UPDATE_SQL})",
        "def migrate(migrator, database, *, fake=False):\n    database.connect()",
        "def migrate(migrator, database, *, fake=False):\n"
        "    with migrator.orm['userlemma']._meta.database.connection_context():\n"
        "        pass",
        # At module level, with a database of its own
        "from utils.db_connection import get_db_config\n"
        f"get_db_config()._connect().cursor().execute({UPDATE_SQL})",
        "from utils.db_connection import get_db_config\n"
        f"get_db_config().execute_sql({UPDATE_SQL})",
    ],
)
def test_replay_stops_before_a_statement_reaches_the_database(
    populated_db, statements, migrations_copy, code, proxied, connection_open
):
    (migrations_copy / "998_old.py").write_text(code + "\n")
    database = populated_db
    if proxied:
        database = DatabaseProxy()
        database.initialize(populated_db)
    router = ReplaySafeRouter(database, migrate_dir=str(migrations_copy))
    migrator = Migrator(database)
    router.run_one("034_add_userlemma_table", migrator)
    if not connection_open:
        _close(populated_db)

    with pytest.raises(ReplayTouchedDatabaseError):
        router.run_one("998_old", migrator)

    assert statements == []
    assert populated_db.is_closed() is not connection_open


def test_nothing_from_a_failed_replay_is_run_later(
    populated_db, statements, migrations_copy
):
    new = migrations_copy / "999_new.py"
    new.write_text(
        "def migrate(migrator, database, *, fake=False):\n"
        "    migrator.sql('UPDATE lemma SET commonality = commonality + 1')\n"
        "    if fake:\n"
        "        database.connect()\n"
    )
    router = ReplaySafeRouter(populated_db, migrate_dir=str(migrations_copy))
    migrator = router.migrator
    with pytest.raises(ReplayTouchedDatabaseError):
        # Replays the pending migration too
        router.create("generated", auto=[Sourcedir])
    statements.clear()

    router.run()

    assert router.migrator is not migrator
    assert len([s for s in statements if "commonality + 1" in s]) == 1


def test_model_left_bound_by_a_replay_is_not_silently_ignored_later(
    populated_db, migrations_copy
):
    (migrations_copy / "998_old.py").write_text(
        "def migrate(migrator, database, *, fake=False):\n"
        "    database.bind([migrator.orm['userlemma']])\n"
    )
    (migrations_copy / "999_new.py").write_text(
        "def migrate(migrator, database, *, fake=False):\n"
        "    migrator.orm['userlemma'].update(ignored_dt=None).execute()\n"
    )
    populated_db.execute_sql(
        "INSERT INTO migratehistory (name, migrated_at) VALUES ('998_old', now())"
    )
    router = ReplaySafeRouter(populated_db, migrate_dir=str(migrations_copy))

    with pytest.raises(ReplayTouchedDatabaseError):
        router.run()

    assert "999_new" not in router.done


def test_new_migration_can_use_a_model_from_a_replayed_one(
    populated_db, migrations_copy
):
    (migrations_copy / "999_new.py").write_text(
        "def migrate(migrator, database, *, fake=False):\n"
        "    migrator.orm['userlemma'].update(ignored_dt=None).execute()\n"
    )

    _migrate(populated_db, migrations_copy)

    assert populated_db.execute_sql("SELECT ignored_dt FROM userlemma").fetchall() == [
        (None,)
    ]


LEFTOVERS = {
    "lemmaaudio": "voice_name",
    "phrase": "difficulty_level",
    "sentence": "audio_data",
}
DROP_LEFTOVERS = "049_drop_leftover_columns"


@pytest.fixture
def db_with_leftovers(fresh_db):
    """Migrated as far as 048, with a lemma audio row from before 045."""
    router = ReplaySafeRouter(fresh_db, migrate_dir=str(MIGRATIONS_DIR))
    router.run("048_add_sentence_source_fks")
    fresh_db.execute_sql(
        "INSERT INTO lemma (id, created_at, updated_at, lemma, target_language_code, "
        "part_of_speech, translations, is_complete) "
        "VALUES (1000, now(), now(), 'a', 'el', 'noun', '[]', true)"
    )
    fresh_db.execute_sql(
        "INSERT INTO lemmaaudio (created_at, updated_at, lemma_id, provider, voice_name, "
        "audio_data, metadata) VALUES (now(), now(), 1000, 'elevenlabs', 'Old', 'x', "
        """'{"provider": "elevenlabs", "voice_name": "Old"}')"""
    )
    return fresh_db


def leftovers_in(database) -> set:
    return {
        table
        for table, column in LEFTOVERS.items()
        if column in {c.name for c in database.get_columns(table)}
    }


def test_lemma_audio_can_be_saved_once_the_leftover_columns_are_dropped(
    db_with_leftovers, monkeypatch
):
    assert leftovers_in(db_with_leftovers) == set(LEFTOVERS)
    with db_with_leftovers.bind_ctx(get_models()):
        with pytest.raises(IntegrityError, match="voice_name"):
            LemmaAudio.create(lemma=1000, audio_data=b"mp3", metadata={})

    _migrate(db_with_leftovers, MIGRATIONS_DIR)

    assert leftovers_in(db_with_leftovers) == set()
    monkeypatch.setattr(audio_utils, "database", db_with_leftovers)
    monkeypatch.setattr(audio_utils, "ensure_audio_data", lambda **kwargs: b"mp3")
    db_with_leftovers.close()
    with Flask(__name__).app_context(), db_with_leftovers.bind_ctx(get_models()):
        audio_utils.ensure_lemma_audio_variants(
            Lemma.get_by_id(1000), n=2, enforce_auth=False
        )
        voices = [audio.metadata["voice_name"] for audio in LemmaAudio.select()]
    assert len(voices) == 2
    assert "Old" in voices


@pytest.mark.parametrize("already_gone", [*LEFTOVERS, None])
def test_dropping_leftover_columns_copes_with_some_or_all_already_gone(
    db_with_leftovers, already_gone
):
    for table in [already_gone] if already_gone else LEFTOVERS:
        db_with_leftovers.execute_sql(
            f"ALTER TABLE {table} DROP COLUMN {LEFTOVERS[table]}"
        )

    _migrate(db_with_leftovers, MIGRATIONS_DIR)

    assert leftovers_in(db_with_leftovers) == set()


@pytest.mark.parametrize("metadata", ["{}", '{"voice_name": "Other"}'])
@pytest.mark.parametrize("search_path", ["public", "earlier, public"])
def test_voice_name_is_kept_if_the_metadata_lacks_it(
    db_with_leftovers, metadata, search_path
):
    db_with_leftovers.execute_sql("UPDATE lemmaaudio SET metadata = %s", (metadata,))
    router = ReplaySafeRouter(db_with_leftovers, migrate_dir=str(MIGRATIONS_DIR))
    assert router.diff[0] == DROP_LEFTOVERS
    db_with_leftovers.execute_sql("CREATE SCHEMA earlier")
    db_with_leftovers.execute_sql(f"SET search_path = {search_path}")

    with pytest.raises(InternalError, match="differs from metadata"):
        router.run(DROP_LEFTOVERS)

    assert leftovers_in(db_with_leftovers) == set(LEFTOVERS)
    assert DROP_LEFTOVERS not in router.done
