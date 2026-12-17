from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from giftcard.config import BACKEND_DIR, Settings
from giftcard.identity.contracts import Role
from giftcard.identity.service import IdentityService
from giftcard.loyalty.application.service import LoyaltyService
from giftcard.main import create_app
from giftcard.shared.domain.clock import SystemClock
from giftcard.shared.domain.errors import InvalidTransition, InvariantViolation
from giftcard.shared.domain.money import Money
from giftcard.shared.infrastructure.database import (
    create_database_engine,
    create_session_factory,
)


@pytest.fixture
def loyalty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[LoyaltyService, Settings]]:
    url = f"sqlite:///{tmp_path / 'loyalty.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(Config(str(BACKEND_DIR / "alembic.ini")), "head")
    settings = Settings(database_url=url)
    engine = create_database_engine(settings)
    try:
        yield LoyaltyService(create_session_factory(engine), SystemClock()), settings
    finally:
        engine.dispose()


def test_durable_paid_outcome_and_conflicts(
    loyalty: tuple[LoyaltyService, Settings],
) -> None:
    service, settings = loyalty
    customer, order = uuid4(), uuid4()
    service.settle_paid(customer, uuid4(), 0, Money(50000))
    assert service.reserve(customer, order, 200, Money(1000)).discount == Money(200)
    assert service.reserve(customer, order, 200, Money(1000)).reserved_points == 200
    service.settle_paid(customer, order, 200, Money(800))
    engine = create_database_engine(settings)
    try:
        restarted = LoyaltyService(create_session_factory(engine), SystemClock())
        restarted.settle_paid(customer, order, 200, Money(800))
        assert restarted.get_account(customer).balance == 308
        assert restarted.get_account(customer).reserved == 0
        with pytest.raises(InvariantViolation):
            restarted.settle_paid(uuid4(), order, 0, Money(800))
        with pytest.raises(InvalidTransition):
            restarted.release(customer, order)
    finally:
        engine.dispose()


def test_concurrent_reservations_cannot_overspend(
    loyalty: tuple[LoyaltyService, Settings],
) -> None:
    service, _ = loyalty
    customer = uuid4()
    service.settle_paid(customer, uuid4(), 0, Money(30000))
    barrier = Barrier(2)

    def reserve(_: int) -> str:
        barrier.wait(timeout=5)
        try:
            service.reserve(customer, uuid4(), 200, Money(1000))
        except InvariantViolation:
            return "rejected"
        return "reserved"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(reserve, [0, 1])) == ["rejected", "reserved"]
    account = service.get_account(customer)
    assert (account.balance, account.reserved, account.available) == (300, 200, 100)


def test_concurrent_paid_event_awards_once(
    loyalty: tuple[LoyaltyService, Settings],
) -> None:
    service, _ = loyalty
    customer, order = uuid4(), uuid4()
    barrier = Barrier(2)

    def settle(_: int) -> None:
        barrier.wait(timeout=5)
        service.settle_paid(customer, order, 0, Money(50000))

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(settle, [0, 1]))
    account = service.get_account(customer)
    assert account.balance == 500 and len(account.entries) == 1


def test_cancelled_reservation_and_rollback(
    loyalty: tuple[LoyaltyService, Settings],
) -> None:
    service, _ = loyalty
    customer, order = uuid4(), uuid4()
    service.settle_paid(customer, uuid4(), 0, Money(30000))
    service.reserve(customer, order, 200, Money(1000))
    with pytest.raises(InvariantViolation):
        service.settle_paid(customer, order, 200, Money(900))
    assert service.get_account(customer).available == 100
    service.release(customer, order)
    service.release(customer, order)
    assert service.get_account(customer).available == 300
    with pytest.raises(InvalidTransition):
        service.settle_paid(customer, order, 200, Money(800))


def test_customer_read_api_and_role_isolation(
    loyalty: tuple[LoyaltyService, Settings],
) -> None:
    service, settings = loyalty
    engine = create_database_engine(settings)
    try:
        identity = IdentityService(create_session_factory(engine), SystemClock())
        password = "a secure test password"
        buyer = identity.register("buyer@example.com", password)
        identity.register("other@example.com", password)
        identity.register("admin@example.com", password, role=Role.ADMIN)
        service.settle_paid(buyer.user_id, uuid4(), 0, Money(30000))

        def headers(email: str) -> dict[str, str]:
            return {"Authorization": f"Bearer {identity.login(email, password).token}"}

        with TestClient(create_app(settings)) as client:
            assert client.get("/loyalty").status_code == 401
            admin = client.get("/loyalty", headers=headers("admin@example.com"))
            assert admin.status_code == 403
            other = headers("other@example.com")
            assert client.get("/loyalty/history", headers=other).json() == []
            assert client.get("/loyalty", headers=other).json()["balance"] == 0
            buyer_headers = headers("buyer@example.com")
            result = client.get("/loyalty", headers=buyer_headers)
            assert result.json() == {
                "balance": 300,
                "reserved_points": 0,
                "available_points": 300,
            }
            assert result.headers["cache-control"] == "no-store"
            history = client.get("/loyalty/history", headers=buyer_headers).json()
            assert len(history) == 1 and history[0]["earned_points"] == 300
            assert client.post("/loyalty", headers=buyer_headers).status_code == 405
    finally:
        engine.dispose()


def test_loyalty_migration_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.upgrade(config, "0005_cards")
    command.upgrade(config, "head")
    command.check(config)
    engine = create_database_engine(Settings(database_url=url))
    try:
        assert "loyalty_ledger" in inspect(engine).get_table_names()
        command.downgrade(config, "0005_cards")
        tables = inspect(engine).get_table_names()
        assert "loyalty_ledger" not in tables and "loyalty_accounts" not in tables
        assert "cards_gift_cards" in tables and "identity_users" in tables
    finally:
        engine.dispose()
