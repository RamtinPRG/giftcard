from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import inspect, select

from giftcard.catalog.service import CatalogService, ProductData
from giftcard.config import BACKEND_DIR, Settings
from giftcard.identity.service import IdentityService
from giftcard.main import create_app
from giftcard.ordering.application.service import (
    CartConflict,
    LineRequest,
    OrderingService,
)
from giftcard.ordering.infrastructure.models import OrderingEventRow
from giftcard.shared.infrastructure.database import (
    create_database_engine,
    create_session_factory,
)

PASSWORD = "a secure test password"


@dataclass
class MutableClock:
    current: datetime = datetime(2026, 12, 17, tzinfo=UTC)

    def now(self) -> datetime:
        return self.current


@dataclass
class Fixture:
    client: TestClient
    settings: Settings
    catalog: CatalogService
    clock: MutableClock
    buyer: dict[str, str]
    other: dict[str, str]


@pytest.fixture
def ordering(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Fixture]:
    url = f"sqlite:///{tmp_path / 'ordering.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(Config(str(BACKEND_DIR / "alembic.ini")), "head")
    settings = Settings(database_url=url)
    engine = create_database_engine(settings)
    try:
        factory = create_session_factory(engine)
        clock = MutableClock()
        identity = IdentityService(factory, clock)
        tokens = []
        for email in ("buyer@example.com", "other@example.com"):
            identity.register(email, PASSWORD)
            token = identity.login(email, PASSWORD).token
            tokens.append({"Authorization": f"Bearer {token}"})
        with TestClient(create_app(settings, clock)) as client:
            yield Fixture(
                client, settings, CatalogService(factory), clock, tokens[0], tokens[1]
            )
    finally:
        engine.dispose()


def add_cart(f: Fixture) -> tuple[str, dict[str, object]]:
    product = f.catalog.create_product(ProductData("Demo", 4900, 5000))
    line = {
        "product_id": str(product.product_id),
        "version": 1,
        "quantity": 2,
        "recipient": "Recipient@example.com",
    }
    response = f.client.put(
        "/cart", headers=f.buyer, json={"expected_revision": 0, "lines": [line]}
    )
    assert response.status_code == 200, response.text
    assert response.json()["subtotal_cents"] == 9800
    return str(product.product_id), line


def checkout(f: Fixture, revision: int = 1, key: str = "demo-key") -> Response:
    return f.client.post(
        "/orders/checkout",
        headers=f.buyer,
        json={"expected_revision": revision, "idempotency_key": key},
    )


def events(f: Fixture) -> list[OrderingEventRow]:
    engine = create_database_engine(f.settings)
    try:
        with create_session_factory(engine)() as session:
            return list(session.scalars(select(OrderingEventRow)))
    finally:
        engine.dispose()


def test_checkout_snapshot_idempotency_ownership_and_outbox(ordering: Fixture) -> None:
    f = ordering
    assert f.client.get("/cart").status_code == 401
    product_id, _ = add_cart(f)
    response = checkout(f)
    assert response.status_code == 201, response.text
    placed = response.json()
    assert placed["status"] == "pending_payment" and placed["payable_cents"] == 9800
    assert f.client.get("/cart", headers=f.buyer).json()["revision"] == 2
    assert f.client.get("/cart", headers=f.buyer).json()["lines"] == []
    assert checkout(f).json() == placed
    assert checkout(f, key="another-key").status_code == 409
    assert checkout(f, revision=2).status_code == 409
    path = f"/orders/{placed['order_id']}"
    assert f.client.get(path, headers=f.other).status_code == 404
    assert f.client.post(path + "/cancel", headers=f.other).status_code == 404
    assert f.client.get("/orders", headers=f.other).json() == []
    f.catalog.update_product(
        UUID(product_id), ProductData("Demo", 3500, 5000), expected_version=1
    )
    assert f.client.get(path, headers=f.buyer).json() == placed
    records = events(f)
    assert len(records) == 1 and records[0].event_type == "OrderPlaced"
    assert records[0].payload["payable_cents"] == 9800
    assert records[0].published_at is None


def test_checkout_requires_explicit_price_acceptance(ordering: Fixture) -> None:
    f = ordering
    product_id, line = add_cart(f)
    f.catalog.update_product(
        UUID(product_id), ProductData("Demo", 4500, 5000), expected_version=1
    )
    conflict = checkout(f)
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["quotes"][0]["version"] == 2
    assert f.client.get("/orders", headers=f.buyer).json() == []
    assert events(f) == []
    new_line = {**line, "version": 2}
    response = f.client.put(
        "/cart", headers=f.buyer, json={"expected_revision": 1, "lines": [new_line]}
    )
    assert response.status_code == 200
    assert checkout(f, revision=2).json()["payable_cents"] == 9000


def test_inactive_product_and_stale_cart_rejected(ordering: Fixture) -> None:
    f = ordering
    product_id, line = add_cart(f)
    response = f.client.put(
        "/cart", headers=f.buyer, json={"expected_revision": 0, "lines": [line]}
    )
    assert response.status_code == 409
    f.catalog.update_product(
        UUID(product_id), ProductData("Demo", 4900, 5000, False), expected_version=1
    )
    result = checkout(f)
    assert result.status_code == 409
    assert result.json()["detail"]["quotes"][0]["active"] is False
    assert events(f) == []


@pytest.mark.parametrize(
    "changes",
    [{"quantity": 0}, {"quantity": True}, {"recipient": "invalid"}, {"version": 0}],
)
def test_invalid_cart_line(ordering: Fixture, changes: dict[str, object]) -> None:
    f = ordering
    product = f.catalog.create_product(ProductData("Demo", 4900, 5000))
    line = {
        "product_id": str(product.product_id),
        "version": 1,
        "quantity": 1,
        "recipient": "buyer@example.com",
        **changes,
    }
    response = f.client.put(
        "/cart", headers=f.buyer, json={"expected_revision": 0, "lines": [line]}
    )
    assert response.status_code == 422
    assert f.client.get("/cart", headers=f.buyer).json()["revision"] == 0


def test_cancellation_and_exact_expiry_emit_once(ordering: Fixture) -> None:
    f = ordering
    add_cart(f)
    placed = checkout(f).json()
    path = f"/orders/{placed['order_id']}"
    f.clock.current += timedelta(minutes=15) - timedelta(microseconds=1)
    assert f.client.get(path, headers=f.buyer).json()["status"] == "pending_payment"
    f.clock.current += timedelta(microseconds=1)
    expired = f.client.get(path, headers=f.buyer).json()
    assert expired["status"] == "cancelled"
    assert expired["cancellation_reason"] == "expired"
    assert f.client.post(path + "/cancel", headers=f.buyer).json() == expired
    assert checkout(f).json() == expired
    assert sorted(x.event_type for x in events(f)) == ["OrderCancelled", "OrderPlaced"]


def test_empty_and_unimplemented_loyalty_rejected(ordering: Fixture) -> None:
    f = ordering
    assert checkout(f, revision=0).status_code == 422
    add_cart(f)
    response = f.client.post(
        "/orders/checkout",
        headers=f.buyer,
        json={"expected_revision": 1, "idempotency_key": "key", "points": 100},
    )
    assert response.status_code == 422 and events(f) == []


def test_concurrent_checkout_same_cart_revision(ordering: Fixture) -> None:
    f = ordering
    engine = create_database_engine(f.settings)
    try:
        service = OrderingService(create_session_factory(engine), f.catalog, f.clock)
        buyer = uuid4()
        product = f.catalog.create_product(ProductData("Demo", 4900, 5000))
        service.replace_cart(
            buyer, 0, [LineRequest(product.product_id, 1, 1, "x@example.com")]
        )
        barrier = Barrier(2)

        def attempt(key: str) -> str:
            barrier.wait(timeout=5)
            try:
                service.checkout(buyer, 1, key)
                return "created"
            except CartConflict:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert sorted(pool.map(attempt, ["one", "two"])) == ["conflict", "created"]
        assert len(service.list_orders(buyer)) == 1
    finally:
        engine.dispose()


def test_ordering_migration_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.upgrade(config, "0002_catalog")
    command.upgrade(config, "head")
    command.check(config)
    engine = create_database_engine(Settings(database_url=url))
    try:
        assert "ordering_orders" in inspect(engine).get_table_names()
        command.downgrade(config, "0002_catalog")
        tables = inspect(engine).get_table_names()
        assert "ordering_orders" not in tables and "catalog_products" in tables
        assert "identity_users" in tables
    finally:
        engine.dispose()
