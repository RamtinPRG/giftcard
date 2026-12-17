from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "GiftCard"
    app_env: str = "development"
    database_url: str = "sqlite:///./giftcard.db"
    sqlite_busy_timeout_ms: int = Field(default=5000, ge=1, le=60000)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        try:
            url = make_url(value)
        except ArgumentError as exc:
            raise ValueError("Invalid database URL") from exc
        if (
            url.drivername not in {"sqlite", "sqlite+pysqlite"}
            or not url.database
            or url.database == ":memory:"
            or url.database.startswith("file:")
            or url.host is not None
            or url.username is not None
            or url.password is not None
            or url.port is not None
            or url.query
        ):
            raise ValueError("A plain file-based SQLite URL is required")
        return value

    @property
    def resolved_database_url(self) -> URL:
        url = make_url(self.database_url)
        assert url.database is not None  # validated above
        path = (BACKEND_DIR / url.database).resolve()
        return url.set(database=str(path))
