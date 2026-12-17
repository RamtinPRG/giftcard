from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session, sessionmaker

from giftcard.catalog.service import CatalogService, ProductData
from giftcard.config import BACKEND_DIR, Settings
from giftcard.identity.service import IdentityService
from giftcard.main import create_app
from giftcard.ordering.application.service import LineRequest, OrderingService
from giftcard.payment.application.service import PaymentService
from giftcard.payment.domain.model import Outcome, PaymentStatus, PaymentTerms
from giftcard.payment.infrastructure.gateway import SimulatedGateway
from giftcard.payment.infrastructure.models import PaymentEventRow, ProviderRow
from giftcard.shared.domain.clock import SystemClock
from giftcard.shared.domain.errors import InvariantViolation
from giftcard.shared.domain.money import Money
from giftcard.shared.infrastructure.database import (
    create_database_engine,
    create_session_factory,
)

Factory = sessionmaker[Session]


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Factory]:
    url = f"sqlite:///{tmp_path / 'payment.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.upgrade(config, "head")
    engine = create_database_engine(Settings(database_url=url))
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


def terms() -> PaymentTerms:
    return PaymentTerms(uuid4(), uuid4(), uuid4(), Money(4900))


def event_types(db: Factory) -> list[str]:
    with db() as session:
        return list(session.scalars(select(PaymentEventRow.event_type)))


def test_unknown_retry_terminal_result_and_restart(db: Factory) -> None:
    t = terms()
    svc = PaymentService(db, SimulatedGateway(db), SystemClock())
    assert svc.simulate(t, Outcome.UNKNOWN).status == PaymentStatus.PENDING
    assert event_types(db) == []
    # Separate provider instance uses persisted state, not process memory.
    restarted = PaymentService(db, SimulatedGateway(db), SystemClock())
    assert restarted.simulate(t, Outcome.SUCCESS).status == PaymentStatus.SUCCEEDED
    assert restarted.simulate(t, Outcome.FAILURE).status == PaymentStatus.SUCCEEDED
    assert event_types(db) == ["PaymentSucceeded"]
    with db() as session:
        event = session.scalar(select(PaymentEventRow))
        assert event is not None
        assert event.payload["order_id"] == str(t.order_id)
        assert event.payload["amount_cents"] == 4900
        assert event.published_at is None
        assert len(list(session.scalars(select(ProviderRow)))) == 1
    with pytest.raises(InvariantViolation):
        restarted.initiate(PaymentTerms(uuid4(), t.order_id, t.customer_id, t.amount))


def test_failure_cannot_be_retried_as_success(db: Factory) -> None:
    t = terms()
    service = PaymentService(db, SimulatedGateway(db), SystemClock())
    assert service.simulate(t, Outcome.FAILURE).status == PaymentStatus.FAILED
    assert service.simulate(t, Outcome.SUCCESS).status == PaymentStatus.FAILED
    assert event_types(db) == ["PaymentFailed"]


def test_reconcile_after_provider_committed_before_service(db: Factory) -> None:
    t = terms()
    gateway = SimulatedGateway(db)
    service = PaymentService(db, gateway, SystemClock())
    service.initiate(t)
    gateway.charge(t, Outcome.SUCCESS)
    assert service.get(t.payment_id).status == PaymentStatus.PENDING
    assert service.reconcile(t.payment_id).status == PaymentStatus.SUCCEEDED
    assert event_types(db) == ["PaymentSucceeded"]
    service.reconcile(t.payment_id)
    assert event_types(db) == ["PaymentSucceeded"]


def test_refund_retry_and_idempotency(db: Factory) -> None:
    class FlakyGateway(SimulatedGateway):
        fail = True

        def refund(self, payment_id: UUID, amount: Money) -> bool:
            if self.fail:
                self.fail = False
                raise TimeoutError
            return super().refund(payment_id, amount)

    gateway = FlakyGateway(db)
    t = terms()
    service = PaymentService(db, gateway, SystemClock())
    service.simulate(t, Outcome.SUCCESS)
    with pytest.raises(InvariantViolation):
        service.refund(t.payment_id, uuid4())
    pending = service.refund(t.payment_id, t.order_id)
    assert pending.status == PaymentStatus.REFUND_PENDING
    assert service.refund(t.payment_id, t.order_id).status == PaymentStatus.REFUNDED
    assert service.refund(t.payment_id, t.order_id).status == PaymentStatus.REFUNDED
    assert sorted(event_types(db)) == ["PaymentRefunded", "PaymentSucceeded"]
    with db() as session:
        provider = session.get(ProviderRow, t.payment_id)
        assert provider is not None and provider.refunded


def test_concurrent_gateway_results_are_idempotent(db: Factory) -> None:
    t = terms()
    svc = PaymentService(db, SimulatedGateway(db), SystemClock())
    barrier = Barrier(2)

    def run(outcome: Outcome) -> PaymentStatus:
        barrier.wait(timeout=5)
        return svc.simulate(t, outcome).status

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(run, [Outcome.SUCCESS, Outcome.FAILURE]))
    assert statuses[0] == statuses[1]
    assert len(event_types(db)) == 1


def test_customer_payment_api_checks_ownership_and_amount(db: Factory) -> None:
    identity = IdentityService(db, SystemClock())
    password = "a secure test password"
    alice = identity.register("alice@example.com", password)
    identity.register("bob@example.com", password)
    alice_token = identity.login("alice@example.com", password).token
    bob_token = identity.login("bob@example.com", password).token
    alice_headers = {"Authorization": f"Bearer {alice_token}"}
    bob_headers = {"Authorization": f"Bearer {bob_token}"}
    catalog = CatalogService(db)
    product = catalog.create_product(ProductData("Demo", 4900, 5000))
    ordering = OrderingService(db, catalog, SystemClock())
    cart = ordering.replace_cart(
        alice.user_id,
        0,
        [LineRequest(product.product_id, 1, 2, "recipient@example.com")],
    )
    order = ordering.checkout(alice.user_id, cart.revision, "test-key")
    path = f"/orders/{order.terms.order_id}/payment"
    with TestClient(create_app(Settings())) as client:
        assert client.post(path, json={"outcome": "success"}).status_code == 401
        assert (
            client.post(
                path, json={"outcome": "success"}, headers=bob_headers
            ).status_code
            == 404
        )
        assert (
            client.post(
                path,
                json={"outcome": "success", "amount_cents": 1},
                headers=alice_headers,
            ).status_code
            == 422
        )
        response = client.post(path, json={"outcome": "success"}, headers=alice_headers)
        assert response.status_code == 200, response.text
        assert response.json()["amount_cents"] == 9800
        assert response.json()["status"] == "succeeded"
        status = f"/payments/{order.terms.payment_id}"
        assert client.get(status, headers=bob_headers).status_code == 404
        assert client.get(status, headers=alice_headers).json() == response.json()
        # Dispatch is intentionally a later step.
        saved = ordering.get_order(alice.user_id, order.terms.order_id)
        assert saved.status == "pending_payment"
        ordering.cancel_order(alice.user_id, order.terms.order_id)
        assert (
            client.post(
                path, json={"outcome": "success"}, headers=alice_headers
            ).status_code
            == 409
        )


def test_migration_matches_models_and_rolls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.upgrade(config, "0003_ordering")
    command.upgrade(config, "head")
    command.check(config)
    command.downgrade(config, "0003_ordering")
    engine = create_database_engine(Settings(database_url=url))
    try:
        tables = inspect(engine).get_table_names()
        assert not any(name.startswith("payment_") for name in tables)
        assert "ordering_orders" in tables
    finally:
        engine.dispose()
