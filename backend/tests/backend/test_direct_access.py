"""What Supabase's Data API may do with our tables, without going through our API.

See "New Tables" in backend/docs/MIGRATIONS.md.
"""

from threading import Timer

import psycopg2
import pytest
from peewee import ProgrammingError
from psycopg2 import errors, sql

from tests.backend.test_migrations import MIGRATIONS_DIR, _migrate
from tests.backend.test_migrations import fresh_db, populated_db  # noqa: F401
from utils.env_config import DATABASE_URL
from utils.migration_router import ReplaySafeRouter

LIMIT_ACCESS = "050_limit_direct_table_access"
BEFORE = sorted(
    p.stem for p in MIGRATIONS_DIR.glob("[0-9]*.py") if p.stem < LIMIT_ACCESS
)[-1]
ROLES = ("anon", "authenticated")
# The website reads these itself. Everything else goes through our API
WEBSITE_READS = {"lemma", "wordform", "sentence", "phrase", "sourcedir"}


@pytest.fixture(scope="module")
def supabase_roles():
    """Supabase's two public roles, which plain Postgres doesn't have."""
    admin = psycopg2.connect(DATABASE_URL.get_secret_value())
    admin.autocommit = True
    with admin.cursor() as cursor:
        cursor.execute(
            "SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)", (list(ROLES),)
        )
        missing = set(ROLES) - {name for (name,) in cursor.fetchall()}
        for role in missing:
            cursor.execute(sql.SQL("CREATE ROLE {}").format(sql.Identifier(role)))
        yield
        for role in missing:
            cursor.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
    admin.close()


@pytest.fixture
def supabase_db(supabase_roles, fresh_db):  # noqa: F811
    """An empty database set up as a new Supabase project is, before any migrations."""
    fresh_db.execute_sql("GRANT USAGE ON SCHEMA public TO anon, authenticated")
    for things in ("TABLES", "SEQUENCES"):
        fresh_db.execute_sql(
            f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON {things} TO anon, authenticated"
        )
    return fresh_db


def access(database) -> dict:
    """What each role may do to each table, view, column and sequence."""
    rows = database.execute_sql(
        """
        WITH things AS (
            SELECT oid, relname::text AS name, relkind, relacl AS acl FROM pg_class
            WHERE relnamespace = 'public'::regnamespace
            AND relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
            UNION ALL
            SELECT c.oid, c.relname || '.' || a.attname, 'c', a.attacl
            FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
            WHERE c.relnamespace = 'public'::regnamespace
        )
        SELECT role.name, things.name, array_agg(DISTINCT a.privilege_type::text)
        FROM things, aclexplode(things.acl) a, unnest(%s::text[]) AS role(name)
        WHERE a.grantee = 0 OR pg_has_role(role.name, a.grantee, 'USAGE')
        GROUP BY 1, 2
        """,
        (list(ROLES),),
    ).fetchall()
    return {(role, name): set(privileges) for role, name, privileges in rows}


def without_row_level_security(database) -> list[str]:
    return [
        name
        for (name,) in database.execute_sql(
            "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace "
            "AND relkind IN ('r', 'p') AND NOT relrowsecurity"
        ).fetchall()
    ]


def read_as(database, role, table) -> int:
    with database.atomic() as transaction:
        database.execute_sql(f"SET LOCAL ROLE {role}")
        try:
            return len(database.execute_sql(f'SELECT id FROM "{table}"').fetchall())
        finally:
            transaction.rollback()


ONLY_WEBSITE_READS = {
    (role, table): {"SELECT"} for role in ROLES for table in WEBSITE_READS
}


def test_only_the_tables_the_website_reads_are_open(supabase_db):
    """If this fails for a table you have added, see "New Tables" in backend/docs/MIGRATIONS.md."""
    _migrate(supabase_db, MIGRATIONS_DIR)

    assert access(supabase_db) == ONLY_WEBSITE_READS
    assert without_row_level_security(supabase_db) == []
    # Functions that run with their owner's rights would be a way round it
    assert not supabase_db.execute_sql(
        "SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace AND prosecdef"
    ).fetchall()


def test_the_checks_above_notice_an_open_table(supabase_db):
    ReplaySafeRouter(supabase_db, migrate_dir=str(MIGRATIONS_DIR)).run(BEFORE)
    everything = access(supabase_db)
    for role in ROLES:
        assert {"INSERT", "SELECT", "UPDATE", "DELETE"} <= everything[role, "profile"]
        assert "USAGE" in everything[role, "profile_id_seq"]
    assert "profile" in without_row_level_security(supabase_db)

    _migrate(supabase_db, MIGRATIONS_DIR)
    supabase_db.execute_sql("GRANT SELECT (id) ON profile TO PUBLIC")
    assert access(supabase_db) == {
        **ONLY_WEBSITE_READS,
        **{(role, "profile.id"): {"SELECT"} for role in ROLES},
    }


def test_a_new_table_starts_closed(supabase_db):
    _migrate(supabase_db, MIGRATIONS_DIR)
    supabase_db.execute_sql("CREATE TABLE brand_new (id SERIAL PRIMARY KEY)")
    assert access(supabase_db) == ONLY_WEBSITE_READS
    assert without_row_level_security(supabase_db) == ["brand_new"]


def test_what_each_role_can_read(supabase_roles, populated_db):  # noqa: F811
    supabase_db = populated_db
    supabase_db.execute_sql("GRANT USAGE ON SCHEMA public TO anon, authenticated")
    for role in ROLES:
        # Without its policy, a table would look empty rather than give an error
        assert {
            t: read_as(supabase_db, role, t) for t in WEBSITE_READS
        } == dict.fromkeys(WEBSITE_READS, 1)
        with pytest.raises(
            ProgrammingError, match="permission denied for table profile"
        ):
            read_as(supabase_db, role, "profile")

        # Row-level security is a second lock, in case a table is ever granted by mistake
        supabase_db.execute_sql(f"GRANT SELECT ON migratehistory TO {role}")
        assert read_as(supabase_db, role, "migratehistory") == 0


@pytest.mark.parametrize("undo", [False, True])
def test_it_gives_up_if_all_the_waiting_adds_up_to_too_long(supabase_db, undo):
    router = ReplaySafeRouter(supabase_db, migrate_dir=str(MIGRATIONS_DIR))
    router.run(LIMIT_ACCESS if undo else BEFORE)
    before = access(supabase_db), without_row_level_security(supabase_db)

    # Queries on two tables, neither of which takes 5 seconds to finish after the one before
    running = []
    for table, seconds in (("lemma", 3), ("wordform", 7)):
        other = psycopg2.connect(
            dbname=supabase_db.database, **supabase_db.connect_params
        )
        other.cursor().execute(f"SELECT 1 FROM {table}")
        running.append((other, Timer(seconds, other.rollback)))
    for _, timer in running:
        timer.start()
    try:
        with pytest.raises(errors.QueryCanceled, match="statement timeout"):
            router.rollback() if undo else router.run(LIMIT_ACCESS)
    finally:
        for other, timer in running:
            timer.join()
            other.close()

    assert (access(supabase_db), without_row_level_security(supabase_db)) == before
    assert (LIMIT_ACCESS in router.done) == undo


def test_undoing_it_does_not_reopen_the_tables(supabase_db):
    router = ReplaySafeRouter(supabase_db, migrate_dir=str(MIGRATIONS_DIR))
    router.run(LIMIT_ACCESS)
    router.rollback()
    assert LIMIT_ACCESS not in router.done

    assert access(supabase_db) == ONLY_WEBSITE_READS
    assert set(without_row_level_security(supabase_db)) == WEBSITE_READS
    _migrate(supabase_db, MIGRATIONS_DIR)
    assert without_row_level_security(supabase_db) == []
