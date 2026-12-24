"""A fresh database can be built from the migrations, and matches the models.

The rest of the suite creates its tables from the Peewee models, so nothing else notices when
the migrations stop working, for example because a new peewee-migrate dropped a method they call.
"""

from pathlib import Path
from urllib.parse import urlparse

import psycopg2
import pytest
from peewee_migrate import Router
from playhouse.postgres_ext import PostgresqlExtDatabase
from psycopg2 import sql

from db_models import get_models
from utils.env_config import DATABASE_URL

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
    test_db_name = url.path.lstrip("/")
    assert test_db_name.endswith("_test")
    fresh_db_name = f"{test_db_name.removesuffix('_test')}_migrations_test"

    admin = psycopg2.connect(dbname=test_db_name, **credentials)
    admin.autocommit = True  # CREATE/DROP DATABASE can't run in a transaction
    drop = sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(fresh_db_name))
    database = PostgresqlExtDatabase(fresh_db_name, **credentials)
    try:
        with admin.cursor() as cursor:
            cursor.execute(drop)
            cursor.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(
                    sql.Identifier(fresh_db_name)
                )
            )
        # Supabase provides this table, and some migrations have foreign keys to it
        database.execute_sql("CREATE SCHEMA auth")
        database.execute_sql("CREATE TABLE auth.users (id UUID PRIMARY KEY)")
        yield database
    finally:
        database.close()
        with admin.cursor() as cursor:
            cursor.execute(drop)
        admin.close()


def test_migrations_build_a_fresh_database_that_matches_the_models(fresh_db):
    router = Router(fresh_db, migrate_dir=str(MIGRATIONS_DIR))
    on_disk = sorted(path.stem for path in MIGRATIONS_DIR.glob("[0-9]*.py"))

    router.run()

    assert on_disk
    assert sorted(router.done) == on_disk

    missing = []
    for model in get_models():
        table = model._meta.table_name
        columns = {column.name for column in fresh_db.get_columns(table)}
        missing += [
            f"{table}.{column}"
            for column in model._meta.columns
            if column not in columns
        ]
    assert missing == []
