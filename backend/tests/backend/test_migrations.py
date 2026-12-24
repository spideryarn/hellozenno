"""A fresh database can be built from the migrations, and matches the models.

The rest of the suite creates its tables from the Peewee models, so nothing else notices when
the migrations stop working, for example because a new peewee-migrate dropped a method they call.
"""

import uuid
from pathlib import Path
from urllib.parse import urlparse

import psycopg2
import pytest
from peewee_migrate import Router
from playhouse.postgres_ext import PostgresqlExtDatabase
from psycopg2 import sql

from db_models import get_models
from utils.env_config import DATABASE_URL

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
            database = PostgresqlExtDatabase(name, **credentials)
            try:
                # Supabase provides this table, and some migrations have foreign keys to it
                database.execute_sql("CREATE SCHEMA auth")
                database.execute_sql("CREATE TABLE auth.users (id UUID PRIMARY KEY)")
                yield database
            finally:
                database.close()
                cursor.execute(sql.SQL("DROP DATABASE {}").format(identifier))
    finally:
        admin.close()


def test_migrations_build_a_fresh_database_that_matches_the_models(fresh_db):
    router = Router(fresh_db, migrate_dir=str(MIGRATIONS_DIR))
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
