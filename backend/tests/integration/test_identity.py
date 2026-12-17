from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from giftcard.config import BACKEND_DIR, Settings
from giftcard.identity.contracts import Role
from giftcard.identity.models import SessionRow, UserRow
from giftcard.identity.routes import AdminPrincipal
from giftcard.identity.security import token_digest, verify_password
from giftcard.identity.service import SESSION_TTL_SECONDS, IdentityService
from giftcard.main import create_app
from giftcard.shared.infrastructure.database import (
    create_database_engine,
    create_session_factory,
)

PASSWORD = "a secure test password"
EMAIL = "alice@example.com"


@dataclass
class MutableClock:
    current: datetime = datetime(2026, 12, 17, tzinfo=UTC)

    def now(self) -> datetime:
        return self.current


@pytest.fixture
def identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, Settings, MutableClock]]:
    url = f"sqlite:///{tmp_path / 'identity.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.upgrade(config, "head")
    settings = Settings(database_url=url)
    clock = MutableClock()
    app = create_app(settings, clock)

    @app.get("/test/admin")
    def admin_only(principal: AdminPrincipal) -> dict[str, str]:
        return {"role": principal.role.value}

    with TestClient(app) as client:
        yield client, settings, clock


def register(client: TestClient, email: str = EMAIL) -> str:
    response = client.post(
        "/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 201, response.text
    assert response.json()["role"] == "customer"
    return str(response.json()["user_id"])


def login(client: TestClient, email: str = EMAIL) -> str:
    response = client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    assert response.json()["expires_in"] == SESSION_TTL_SECONDS
    assert response.headers["cache-control"] == "no-store"
    return str(response.json()["access_token"])


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_register_login_and_logout(
    identity: tuple[TestClient, Settings, MutableClock],
) -> None:
    client, _, _ = identity
    user_id = register(client, "Alice@EXAMPLE.COM")
    token = login(client)
    assert client.get("/auth/me", headers=auth(token)).json() == {
        "user_id": user_id,
        "role": "customer",
    }
    assert client.post("/auth/logout", headers=auth(token)).status_code == 204
    assert client.get("/auth/me", headers=auth(token)).status_code == 401


def test_duplicate_normalized_email(
    identity: tuple[TestClient, Settings, MutableClock],
) -> None:
    client, _, _ = identity
    register(client)
    response = client.post(
        "/auth/register", json={"email": " ALICE@Example.com ", "password": PASSWORD}
    )
    assert response.status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "invalid", "password": PASSWORD},
        {"email": EMAIL, "password": "short"},
        {"email": EMAIL, "password": PASSWORD, "role": "admin"},
        {"password": PASSWORD},
    ],
)
def test_registration_rejects_invalid_input_without_echoing_password(
    identity: tuple[TestClient, Settings, MutableClock], payload: dict[str, str]
) -> None:
    client, _, _ = identity
    response = client.post("/auth/register", json=payload)
    assert response.status_code == 422
    assert payload["password"] not in response.text


def test_invalid_credentials_and_missing_token(
    identity: tuple[TestClient, Settings, MutableClock],
) -> None:
    client, _, _ = identity
    register(client)
    wrong = client.post(
        "/auth/login", json={"email": EMAIL, "password": "incorrect password"}
    )
    missing = client.post(
        "/auth/login", json={"email": "nobody@example.com", "password": PASSWORD}
    )
    assert wrong.status_code == missing.status_code == 401
    assert wrong.json() == missing.json()
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers=auth("x" * 43)).status_code == 401


def test_exact_expiration_boundary(
    identity: tuple[TestClient, Settings, MutableClock],
) -> None:
    client, _, clock = identity
    register(client)
    token = login(client)
    clock.current += timedelta(seconds=SESSION_TTL_SECONDS - 1)
    assert client.get("/auth/me", headers=auth(token)).status_code == 200
    clock.current += timedelta(seconds=1)
    assert client.get("/auth/me", headers=auth(token)).status_code == 401


def test_password_and_token_are_not_stored_in_plaintext(
    identity: tuple[TestClient, Settings, MutableClock],
) -> None:
    client, settings, _ = identity
    register(client)
    token = login(client)
    engine = create_database_engine(settings)
    try:
        with create_session_factory(engine)() as session:
            user = session.scalar(select(UserRow))
            record = session.scalar(select(SessionRow))
            assert user is not None and record is not None
            assert PASSWORD not in user.password_hash
            assert verify_password(PASSWORD, user.password_hash)
            assert record.digest == token_digest(token)
            assert token != record.digest
    finally:
        engine.dispose()


def test_admin_authorization(
    identity: tuple[TestClient, Settings, MutableClock],
) -> None:
    client, settings, clock = identity
    register(client)
    assert client.get("/test/admin", headers=auth(login(client))).status_code == 403
    engine = create_database_engine(settings)
    try:
        service = IdentityService(create_session_factory(engine), clock)
        service.register("admin@example.com", PASSWORD, role=Role.ADMIN)
    finally:
        engine.dispose()
    token = login(client, "admin@example.com")
    assert client.get("/test/admin", headers=auth(token)).json() == {"role": "admin"}


def test_sessions_survive_app_restart_and_logout_is_per_session(
    identity: tuple[TestClient, Settings, MutableClock],
) -> None:
    client, settings, clock = identity
    register(client)
    first, second = login(client), login(client)
    assert first != second
    with TestClient(create_app(settings, clock)) as restarted:
        assert restarted.get("/auth/me", headers=auth(first)).status_code == 200
        assert restarted.post("/auth/logout", headers=auth(first)).status_code == 204
        assert restarted.get("/auth/me", headers=auth(first)).status_code == 401
        assert restarted.get("/auth/me", headers=auth(second)).status_code == 200


def test_identity_migration_matches_models_and_is_reversible(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'identity_migration.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.upgrade(config, "head")
    command.check(config)
    command.downgrade(config, "base")
    engine = create_database_engine(Settings(database_url=url))
    try:
        tables = inspect(engine).get_table_names()
        assert "identity_users" not in tables
        assert "identity_sessions" not in tables
    finally:
        engine.dispose()
