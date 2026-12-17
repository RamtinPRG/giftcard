from pathlib import Path

import pytest
from pydantic import ValidationError

from giftcard.config import BACKEND_DIR, Settings


def test_relative_database_path_does_not_depend_on_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    settings = Settings(database_url="sqlite:///./giftcard.db", _env_file=None)
    assert settings.resolved_database_url.database == str(BACKEND_DIR / "giftcard.db")


def test_absolute_database_path_is_preserved(tmp_path: Path) -> None:
    path = tmp_path / "database.db"
    settings = Settings(database_url=f"sqlite:///{path}", _env_file=None)
    assert settings.resolved_database_url.database == str(path)


def test_environment_overrides_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = tmp_path / ".env"
    env.write_text("APP_NAME=From file\nAPP_ENV=test\nUNRELATED=ignored\n")
    monkeypatch.setenv("APP_NAME", "From environment")
    monkeypatch.delenv("APP_ENV", raising=False)
    settings = Settings(_env_file=env)
    assert settings.app_name == "From environment"
    assert settings.app_env == "test"


@pytest.mark.parametrize(
    "url",
    ["postgresql://localhost/db", "sqlite://", "sqlite:///:memory:", "not-a-url"],
)
def test_only_file_based_sqlite_is_supported(url: str) -> None:
    with pytest.raises(ValidationError):
        Settings(database_url=url, _env_file=None)
