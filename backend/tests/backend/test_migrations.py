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
from peewee import CharField, Model
from psycopg2 import sql

from db_models import get_models
from utils.db_connection import MonitoredPooledPostgresqlExtDatabase
from utils.env_config import DATABASE_URL
from utils.migration_router import ReplaySafeRouter, ReplayTouchedDatabaseError

# Columns the models no longer have, but which the migrations leave behind. 038, 045 and 047
# were meant to drop three of them, and silently did not: see backend/docs/MIGRATIONS.md,
# "Removing Fields". A new migration that drops one should also remove it from here.
KNOWN_LEFTOVER_COLUMNS = {
    "lemmaaudio.voice_name",
    "phrase.difficulty_level",
    "sentence.audio_data",
    "sentence.lemma_words",
}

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


@pytest.mark.parametrize(
    "statement",
    [
        # A model that is still bound to the real database
        'migrator.orm["userlemma"].update(ignored_dt=None).execute()',
        # Going round execute_sql
        "database.connection().cursor().execute(\"UPDATE lemma SET etymology = 'replayed'\")",
        "database.cursor().execute(\"UPDATE lemma SET etymology = 'replayed'\")",
        "database.connect()",
    ],
)
@pytest.mark.parametrize("connection_open", [True, False])
def test_replay_stops_before_a_statement_reaches_the_database(
    populated_db, migrations_copy, statement, connection_open
):
    (migrations_copy / "998_old.py").write_text(
        f"def migrate(migrator, database, *, fake=False):\n    {statement}\n"
    )
    (migrations_copy / "999_new.py").write_text(EMPTY_MIGRATION)
    populated_db.execute_sql(
        "INSERT INTO migratehistory (name, migrated_at) VALUES ('998_old', now())"
    )
    before = snapshot(populated_db)
    if not connection_open:
        populated_db.close()
        populated_db.close_idle()

    router = ReplaySafeRouter(populated_db, migrate_dir=str(migrations_copy))
    with pytest.raises(ReplayTouchedDatabaseError):
        router.run()

    assert snapshot(populated_db) == before
    assert "999_new" not in router.done
