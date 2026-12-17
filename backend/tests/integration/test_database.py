from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from giftcard.config import Settings
from giftcard.shared.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    transaction,
)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        sqlite_busy_timeout_ms=1234,
        _env_file=None,
    )
    engine = create_database_engine(settings)
    try:
        yield engine
    finally:
        engine.dispose()


def test_pragmas_are_applied_on_each_connection(engine: Engine) -> None:
    with engine.connect() as first, engine.connect() as second:
        for connection in (first, second):
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            journal_mode = connection.exec_driver_sql(
                "PRAGMA journal_mode"
            ).scalar_one()
            busy_timeout = connection.exec_driver_sql(
                "PRAGMA busy_timeout"
            ).scalar_one()
            assert journal_mode == "wal"
            assert busy_timeout == 1234


def test_foreign_keys_are_enforced(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql(
            "CREATE TABLE child (parent_id INTEGER REFERENCES parent(id))"
        )
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.exec_driver_sql("INSERT INTO child VALUES (123)")


def test_transaction_commits_or_rolls_back(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE example (value INTEGER)")
    factory = create_session_factory(engine)
    with transaction(factory) as session:
        session.execute(text("INSERT INTO example VALUES (1)"))
    with pytest.raises(RuntimeError), transaction(factory) as session:
        session.execute(text("INSERT INTO example VALUES (2)"))
        raise RuntimeError("abort")
    with engine.connect() as connection:
        values = connection.exec_driver_sql("SELECT value FROM example").scalars().all()
        assert values == [1]
