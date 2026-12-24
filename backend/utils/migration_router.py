"""A peewee-migrate Router whose replay of old migrations can't touch the database."""

from contextlib import ExitStack, contextmanager
from unittest import mock

import peewee as pw
from peewee_migrate import Router
from playhouse.postgres_ext import PostgresqlExtDatabase


class ReplayTouchedDatabaseError(RuntimeError):
    """An old migration tried to reach a real database while being replayed."""


class _EmptyCursor:
    """The result of a statement that was never run."""

    rowcount = 0
    description = ()

    def fetchone(self) -> None:
        return None

    def fetchmany(self, *args, **kwargs) -> list:
        return []

    def fetchall(self) -> list:
        return []

    def __iter__(self):
        return iter(())

    def close(self) -> None:
        pass


class _OfflineDatabase(PostgresqlExtDatabase):
    """Stands in for the database during a replay: statements and transactions do nothing."""

    def __init__(self):
        super().__init__(None)

    def execute_sql(self, *args, **kwargs) -> _EmptyCursor:
        return _EmptyCursor()

    def begin(self, *args, **kwargs) -> None:
        pass

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass


def _refuse(*args, **kwargs):
    raise ReplayTouchedDatabaseError(
        "An old migration tried to use a real database connection while being replayed, "
        "so it was stopped. It should do nothing immediately when `fake` is true. "
        "See backend/docs/MIGRATIONS.md."
    )


@contextmanager
def _connections_refused(database: pw.Database):
    """Refuse every connection and cursor on this database, and on others of its classes."""
    with ExitStack() as patches:
        for cls in type(database).__mro__:
            for name in ("connect", "connection", "cursor"):
                if name in vars(cls):
                    patches.enter_context(mock.patch.object(cls, name, _refuse))
        yield


class ReplaySafeRouter(Router):
    """Replaying old migrations must not change data.

    Before it runs, rolls back or auto-generates a migration, peewee-migrate replays the ones
    already applied, with `fake=True`, to rebuild its picture of the schema. Its own block on
    their SQL doesn't work for `PostgresqlExtDatabase`, which overrides `execute_sql`.

    So a replayed migration gets an offline stand-in for `database`, where SQL is discarded and
    queries return no rows. Anything that reaches a real connection some other way, such as
    through a model bound to it, raises before it runs.
    """

    def read(self, name: str):
        migrate, rollback = super().read(name)

        def replay_safe_migrate(migrator, database, *, fake: bool = False):
            if not fake:
                return migrate(migrator, database, fake=False)
            with _connections_refused(database):
                return migrate(migrator, _OfflineDatabase(), fake=True)

        return replay_safe_migrate, rollback
