"""A peewee-migrate Router whose replay of old migrations can't touch the database."""

from contextlib import ExitStack, contextmanager
from threading import RLock
from unittest import mock

import peewee as pw
from peewee_migrate import Migrator, Router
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
    """Stands in for the database during a replay: statements and transactions do nothing.

    Once the replay is over they raise instead, in case a migration left a model bound to it:
    a later migration using that model would otherwise be recorded as applied but do nothing.
    """

    def __init__(self):
        super().__init__(None)
        self.replaying = True

    def _discard(self) -> None:
        if not self.replaying:
            raise ReplayTouchedDatabaseError(
                "A model is still bound to the stand-in database of an earlier replay. "
                "Old migrations should use `database.bind_ctx`, not `bind`."
            )

    def execute_sql(self, *args, **kwargs) -> _EmptyCursor:
        self._discard()
        return _EmptyCursor()

    def begin(self, *args, **kwargs) -> None:
        self._discard()

    def commit(self) -> None:
        self._discard()

    def rollback(self) -> None:
        self._discard()


def _refuse(*args, **kwargs):
    raise ReplayTouchedDatabaseError(
        "An old migration tried to use a real database connection while being replayed, "
        "so it was stopped. It should use only the `migrator` and `database` it is given. "
        "See backend/docs/MIGRATIONS.md."
    )


_replay_lock = RLock()


@contextmanager
def _connections_refused(database: pw.Database | pw.Proxy):
    """Refuse to open, use or close a connection on this database, or others of its classes.

    This affects the whole process, so don't replay migrations inside a running web server.
    """
    if isinstance(database, pw.Proxy):
        database = database.obj
    with _replay_lock, ExitStack() as patches:
        for cls in type(database).__mro__:
            for name in (
                "connect",
                "_connect",
                "connection",
                "cursor",
                "close",
                "_close",
            ):
                if name in vars(cls):
                    patches.enter_context(mock.patch.object(cls, name, _refuse))
        yield


class ReplaySafeRouter(Router):
    """Replaying old migrations must not change data.

    Before it runs, rolls back or auto-generates a migration, peewee-migrate replays the ones
    already applied, with `fake=True`, to rebuild its picture of the schema. Its own block on
    their SQL doesn't work for `PostgresqlExtDatabase`, which overrides `execute_sql`.

    So a replayed migration gets an offline stand-in for `database`, where SQL is discarded and
    queries return no rows. Anything that asks Peewee for a real connection some other way, such
    as through a model bound to it, raises before it runs.
    """

    def run_one(
        self,
        name: str,
        migrator: Migrator,
        *,
        fake: bool = True,
        downgrade: bool = False,
        force: bool = False,
    ) -> str:
        if not fake:
            return super().run_one(
                name, migrator, fake=False, downgrade=downgrade, force=force
            )

        offline = _OfflineDatabase()
        try:
            with _connections_refused(self.database):
                # Reading a migration runs its module-level code, so that is guarded too
                migrate, _ = self.read(name)
                migrate(migrator, offline, fake=True)
        except Exception:
            # Its picture of the schema is incomplete, so don't let a later run reuse it
            self.__dict__.pop("migrator", None)
            self.logger.exception("Replaying migration failed: %s", name)
            raise
        finally:
            offline.replaying = False
            migrator.__ops__ = []

        if force:  # record it as applied, without running it
            self.model.create(name=name)
            self.logger.info("Done %s", name)
        return name
