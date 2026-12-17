from contextlib import closing
from pathlib import Path
from sqlite3 import connect

import pytest
from alembic import command
from alembic.config import Config

from giftcard.config import BACKEND_DIR


def test_migrations_use_configured_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
    monkeypatch.chdir(tmp_path)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(config, "head")
    assert path.is_file()


def test_migration_schema_and_revision_are_committed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scripts = tmp_path / "scripts"
    versions = scripts / "versions"
    versions.mkdir(parents=True)
    (scripts / "env.py").write_text((BACKEND_DIR / "alembic/env.py").read_text())
    (versions / "test_revision.py").write_text(
        """from alembic import op
import sqlalchemy as sa

revision = "test_revision"
down_revision = None


def upgrade():
    op.create_table("example", sa.Column("id", sa.Integer, primary_key=True))


def downgrade():
    op.drop_table("example")
"""
    )
    path = tmp_path / "migration.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
    config = Config()
    config.set_main_option("script_location", str(scripts))
    command.upgrade(config, "head")
    with closing(connect(path)) as connection:
        row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        assert row == ("test_revision",)
        assert connection.execute("SELECT * FROM example").fetchall() == []
    command.downgrade(config, "base")
    with closing(connect(path)) as connection:
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        assert ("example",) not in tables
        assert connection.execute("SELECT * FROM alembic_version").fetchall() == []
