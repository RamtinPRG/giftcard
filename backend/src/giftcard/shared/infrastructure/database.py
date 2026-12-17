from collections.abc import Iterator
from contextlib import contextmanager
from sqlite3 import Connection

from sqlalchemy import Engine, MetaData, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from giftcard.config import Settings


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


def create_database_engine(settings: Settings) -> Engine:
    """Build a file-backed SQLite engine with explicit transaction control."""
    engine = create_engine(
        settings.resolved_database_url,
        connect_args={"autocommit": False},
    )

    def configure_connection(
        connection: Connection, _connection_record: object
    ) -> None:
        # Foreign keys and journal mode must be configured outside a transaction.
        previous = connection.autocommit
        connection.autocommit = True
        try:
            cursor = connection.cursor()
            try:
                cursor.execute(f"PRAGMA busy_timeout={settings.sqlite_busy_timeout_ms}")
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA journal_mode=WAL")
                result = cursor.fetchone()
                if result is None or result[0].lower() != "wal":
                    raise RuntimeError("SQLite could not enable WAL mode")
            finally:
                cursor.close()
        finally:
            connection.autocommit = previous

    event.listen(engine, "connect", configure_connection)
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def transaction(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Commit once on success, roll back on failure, and always close."""
    with factory.begin() as session:
        yield session
