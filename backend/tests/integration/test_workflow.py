from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, update
from sqlalchemy.orm import Session, sessionmaker

from giftcard.cards.application.service import CardService
from giftcard.cards.domain.model import VALIDITY, CardStatus
from giftcard.cards.infrastructure.delivery import SimulatedEmailDelivery
from giftcard.cards.infrastructure.models import CardEventRow, CardRow, DeliveryRow
from giftcard.catalog.service import CatalogService, ProductData
from giftcard.config import BACKEND_DIR, Settings
from giftcard.identity.service import IdentityService
from giftcard.integration.workflow import Workflow
from giftcard.loyalty.application.service import LoyaltyService
from giftcard.loyalty.contracts import ReservationQuote
from giftcard.main import create_app
from giftcard.ordering.application.service import (
    CartConflict,
    LineRequest,
    OrderingService,
)
from giftcard.ordering.domain.model import Order, OrderStatus
from giftcard.ordering.infrastructure.models import CheckoutIntentRow, OrderingEventRow
from giftcard.payment.application.service import PaymentService
from giftcard.payment.domain.model import Outcome, PaymentStatus, PaymentTerms
from giftcard.payment.infrastructure.gateway import SimulatedGateway
from giftcard.payment.infrastructure.models import PaymentEventRow, ProviderRow
from giftcard.shared.domain.errors import InvariantViolation
from giftcard.shared.domain.money import Money
from giftcard.shared.infrastructure.database import (
    create_database_engine,
    create_session_factory,
    transaction,
)


@dataclass
class MutableClock:
    current: datetime = datetime(2026, 12, 17, tzinfo=UTC)

    def now(self) -> datetime:
        return self.current


@dataclass
class Fixture:
    factory: sessionmaker[Session]
    settings: Settings
    clock: MutableClock
    catalog: CatalogService
    loyalty: LoyaltyService
    ordering: OrderingService
    gateway: SimulatedGateway
    payment: PaymentService
    cards: CardService
    workflow: Workflow

    def place(self, buyer: UUID, *, points: int = 0, quantity: int = 2) -> Order:
        product = self.catalog.create_product(ProductData("Demo", 10000, 11000))
        cart = self.ordering.get_cart(buyer)
        cart = self.ordering.replace_cart(
            buyer,
            cart.revision,
            [LineRequest(product.product_id, 1, quantity, "recipient@example.com")],
        )
        return self.ordering.checkout(buyer, cart.revision, str(uuid4()), points)

    def drain(self) -> None:
        for _ in range(4):
            self.workflow.tick()


@pytest.fixture
def flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Fixture]:
    url = f"sqlite:///{tmp_path / 'workflow.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(Config(str(BACKEND_DIR / "alembic.ini")), "head")
    settings = Settings(database_url=url)
    engine = create_database_engine(settings)
    try:
        factory = create_session_factory(engine)
        clock = MutableClock()
        catalog = CatalogService(factory)
        loyalty = LoyaltyService(factory, clock)
        ordering = OrderingService(factory, catalog, clock, loyalty)
        gateway = SimulatedGateway(factory)
        payment = PaymentService(factory, gateway, clock)
        cards = CardService(factory, SimulatedEmailDelivery(factory, clock), clock)
        workflow = Workflow(factory, ordering, payment, cards, loyalty, clock)
        yield Fixture(
            factory,
            settings,
            clock,
            catalog,
            loyalty,
            ordering,
            gateway,
            payment,
            cards,
            workflow,
        )
    finally:
        engine.dispose()


def payment_terms(order: Order) -> PaymentTerms:
    terms = order.terms
    return PaymentTerms(
        terms.payment_id, terms.order_id, terms.customer_id, terms.payable
    )


def test_purchase_fulfillment_and_redeem_points(flow: Fixture) -> None:
    buyer = uuid4()
    first = flow.place(buyer)
    flow.workflow.tick()
    assert flow.payment.get(first.terms.payment_id).status == PaymentStatus.PENDING
    flow.payment.simulate(payment_terms(first), Outcome.SUCCESS)
    flow.drain()
    saved = flow.ordering.get_order(buyer, first.terms.order_id)
    assert saved.status == OrderStatus.FULFILLED
    assert flow.loyalty.get_account(buyer).balance == 200
    second = flow.place(buyer, points=100)
    assert second.terms.payable == Money(19900)
    account = flow.loyalty.get_account(buyer)
    assert (account.balance, account.reserved, account.available) == (200, 100, 100)
    flow.payment.simulate(payment_terms(second), Outcome.SUCCESS)
    flow.drain()
    saved = flow.ordering.get_order(buyer, second.terms.order_id)
    assert saved.status == OrderStatus.FULFILLED
    account = flow.loyalty.get_account(buyer)
    assert (account.balance, account.reserved, account.available) == (299, 0, 299)
    cards = flow.cards.list_cards(buyer)
    assert len(cards) == len({card.code for card in cards}) == 4
    assert all(card.status == CardStatus.DELIVERED for card in cards)
    assert all(card.terms.denomination == Money(11000) for card in cards)
    assert all(not outbox.pending() for outbox in flow.workflow.outboxes)


@pytest.mark.parametrize("outcome", [Outcome.FAILURE, Outcome.UNKNOWN])
def test_failure_or_expiration_releases_points(flow: Fixture, outcome: Outcome) -> None:
    buyer = uuid4()
    flow.loyalty.settle_paid(buyer, uuid4(), 0, Money(20000))
    order = flow.place(buyer, points=100)
    flow.payment.simulate(payment_terms(order), outcome)
    if outcome == Outcome.UNKNOWN:
        flow.clock.current = order.terms.expires_at
    flow.drain()
    saved = flow.ordering.get_order(buyer, order.terms.order_id)
    assert saved.status == OrderStatus.CANCELLED
    assert flow.loyalty.get_account(buyer).available == 200
    assert flow.cards.list_cards(buyer) == []


def test_late_payment_refunded_without_fulfillment(flow: Fixture) -> None:
    buyer = uuid4()
    flow.loyalty.settle_paid(buyer, uuid4(), 0, Money(20000))
    order = flow.place(buyer, points=100)
    terms = payment_terms(order)
    flow.payment.initiate(terms)
    # The provider committed success but the application did not see the result.
    flow.gateway.charge(terms, Outcome.SUCCESS)
    flow.clock.current = order.terms.expires_at
    flow.drain()
    assert flow.payment.get(terms.payment_id).status == PaymentStatus.REFUNDED
    saved = flow.ordering.get_order(buyer, terms.order_id)
    assert saved.status == OrderStatus.CANCELLED
    assert flow.loyalty.get_account(buyer).available == 200
    assert flow.cards.list_cards(buyer) == []
    with flow.factory() as session:
        provider = session.get(ProviderRow, terms.payment_id)
        assert provider is not None and provider.refunded


def test_replaying_acknowledged_events_has_no_duplicate_effects(flow: Fixture) -> None:
    buyer = uuid4()
    order = flow.place(buyer)
    flow.payment.simulate(payment_terms(order), Outcome.SUCCESS)
    flow.drain()
    # Simulate lost acknowledgements after all consumer transactions committed.
    with transaction(flow.factory) as session:
        session.execute(update(OrderingEventRow).values(published_at=None))
        session.execute(update(PaymentEventRow).values(published_at=None))
        session.execute(update(CardEventRow).values(published_at=None))
    flow.drain()
    saved = flow.ordering.get_order(buyer, order.terms.order_id)
    assert saved.status == OrderStatus.FULFILLED
    assert flow.loyalty.get_account(buyer).balance == 200
    with flow.factory() as session:
        assert len(list(session.scalars(select(CardRow)))) == 2
        assert len(list(session.scalars(select(DeliveryRow)))) == 2
        assert len(list(session.scalars(select(ProviderRow)))) == 1
    assert all(not outbox.pending() for outbox in flow.workflow.outboxes)


def test_recover_checkout_after_reservation_commits(flow: Fixture) -> None:
    class InterruptedLoyalty(LoyaltyService):
        def reserve(
            self, customer_id: UUID, order_id: UUID, points: int, subtotal: Money
        ) -> ReservationQuote:
            super().reserve(customer_id, order_id, points, subtotal)
            raise TimeoutError("simulated interruption")

    buyer = uuid4()
    flow.loyalty.settle_paid(buyer, uuid4(), 0, Money(30000))
    product = flow.catalog.create_product(ProductData("Demo", 10000, 11000))
    cart = flow.ordering.replace_cart(
        buyer, 0, [LineRequest(product.product_id, 1, 1, "recipient@example.com")]
    )
    interrupted = OrderingService(
        flow.factory,
        flow.catalog,
        flow.clock,
        InterruptedLoyalty(flow.factory, flow.clock),
    )
    with pytest.raises(TimeoutError):
        interrupted.checkout(buyer, cart.revision, "interrupted", 100)
    assert flow.loyalty.get_account(buyer).reserved == 100
    assert flow.ordering.list_orders(buyer) == []
    # A new cart revision must survive recovery of the already accepted quote.
    newer = flow.ordering.replace_cart(
        buyer, cart.revision, [LineRequest(product.product_id, 1, 2, "new@example.com")]
    )
    flow.drain()
    orders = flow.ordering.list_orders(buyer)
    assert len(orders) == 1 and orders[0].terms.reserved_points == 100
    assert flow.ordering.get_cart(buyer) == newer
    assert flow.ordering.checkout(buyer, cart.revision, "interrupted", 100) == orders[0]
    with pytest.raises(CartConflict):
        flow.ordering.checkout(buyer, cart.revision, "interrupted", 0)


def test_failed_reservation_aborts_and_allows_fresh_checkout(flow: Fixture) -> None:
    buyer = uuid4()
    product = flow.catalog.create_product(ProductData("Demo", 10000, 11000))
    cart = flow.ordering.replace_cart(
        buyer, 0, [LineRequest(product.product_id, 1, 1, "recipient@example.com")]
    )
    with pytest.raises(InvariantViolation):
        flow.ordering.checkout(buyer, cart.revision, "unaffordable", 100)
    assert flow.ordering.pending_checkouts() == []
    assert flow.ordering.list_orders(buyer) == []
    with flow.factory() as session:
        intent = session.scalar(select(CheckoutIntentRow))
        assert intent is not None and intent.status == "released"
        assert list(session.scalars(select(OrderingEventRow))) == []
    current = flow.ordering.get_cart(buyer)
    assert current.lines == cart.lines
    fresh = flow.ordering.checkout(buyer, current.revision, "fresh")
    assert fresh.terms.discount == Money(0)


def test_concurrent_discounted_checkout_claims_revision_once(flow: Fixture) -> None:
    buyer = uuid4()
    flow.loyalty.settle_paid(buyer, uuid4(), 0, Money(30000))
    product = flow.catalog.create_product(ProductData("Demo", 10000, 11000))
    cart = flow.ordering.replace_cart(
        buyer, 0, [LineRequest(product.product_id, 1, 1, "recipient@example.com")]
    )
    barrier = Barrier(2)

    def checkout(key: str) -> str:
        barrier.wait(timeout=5)
        try:
            flow.ordering.checkout(buyer, cart.revision, key, 100)
        except CartConflict:
            return "conflict"
        return "placed"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(checkout, ["one", "two"])) == ["conflict", "placed"]
    assert len(flow.ordering.list_orders(buyer)) == 1
    assert flow.loyalty.get_account(buyer).reserved == 100


def test_delivery_retry_and_expired_fulfillment_exception(flow: Fixture) -> None:
    class UnavailableDelivery(SimulatedEmailDelivery):
        def deliver(
            self, card_id: UUID, recipient: str, code: str, expires_at: datetime
        ) -> bool:
            return False

    buyer = uuid4()
    order = flow.place(buyer, quantity=1)
    flow.workflow.cards = CardService(
        flow.factory, UnavailableDelivery(flow.factory, flow.clock), flow.clock
    )
    flow.payment.simulate(payment_terms(order), Outcome.SUCCESS)
    flow.drain()
    saved = flow.ordering.get_order(buyer, order.terms.order_id)
    assert saved.status == OrderStatus.PAID
    card = flow.cards.list_cards(buyer)[0]
    assert card.status == CardStatus.ISSUED
    assert flow.loyalty.get_account(buyer).balance == 100
    assert any(e.event_type == "OrderPaid" for e in flow.workflow.outboxes[0].pending())
    flow.workflow.cards = flow.cards
    flow.clock.current += VALIDITY
    flow.drain()
    saved = flow.ordering.get_order(buyer, order.terms.order_id)
    assert saved.status == OrderStatus.PAID
    assert saved.fulfillment_error == "gift_card_expired_before_delivery"
    assert flow.cards.get(card.card_id).status == CardStatus.EXPIRED
    assert not flow.workflow.outboxes[0].pending()


def test_worker_completes_api_purchase(flow: Fixture) -> None:
    identity = IdentityService(flow.factory, flow.clock)
    password = "a secure test password"
    identity.register("buyer@example.com", password)
    token = identity.login("buyer@example.com", password).token
    headers = {"Authorization": f"Bearer {token}"}
    product = flow.catalog.create_product(ProductData("Demo", 10000, 11000))
    with TestClient(create_app(flow.settings, flow.clock, run_worker=True)) as client:
        response = client.put(
            "/cart",
            headers=headers,
            json={
                "expected_revision": 0,
                "lines": [
                    {
                        "product_id": str(product.product_id),
                        "version": 1,
                        "quantity": 1,
                        "recipient": "recipient@example.com",
                    }
                ],
            },
        )
        assert response.status_code == 200, response.text
        response = client.post(
            "/orders/checkout",
            headers=headers,
            json={"expected_revision": 1, "idempotency_key": "api-purchase"},
        )
        assert response.status_code == 201, response.text
        order_path = f"/orders/{response.json()['order_id']}"
        response = client.post(
            order_path + "/payment", headers=headers, json={"outcome": "success"}
        )
        assert response.status_code == 200, response.text
        deadline = monotonic() + 8
        while monotonic() < deadline:
            if client.get(order_path, headers=headers).json()["status"] == "fulfilled":
                break
            sleep(0.1)
        assert client.get(order_path, headers=headers).json()["status"] == "fulfilled"
        assert client.get("/loyalty", headers=headers).json()["balance"] == 100
        cards = client.get("/cards", headers=headers).json()
        assert len(cards) == 1 and cards[0]["code"].startswith("DEMO-")
        assert (
            client.post(
                order_path + "/payment", headers=headers, json={"outcome": "success"}
            ).json()["status"]
            == "succeeded"
        )


def test_integration_migration_round_trip(
    flow: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", flow.settings.database_url)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.check(config)
    command.downgrade(config, "0006_loyalty")
    engine = create_database_engine(flow.settings)
    try:
        assert "ordering_checkout_intents" not in inspect(engine).get_table_names()
        assert "fulfillment_error" not in {
            column["name"] for column in inspect(engine).get_columns("ordering_orders")
        }
        command.upgrade(config, "head")
        command.check(config)
    finally:
        engine.dispose()


def test_retry_delivery_after_temporary_failure(flow: Fixture) -> None:
    class FlakyDelivery(SimulatedEmailDelivery):
        fail = True

        def deliver(
            self, card_id: UUID, recipient: str, code: str, expires_at: datetime
        ) -> bool:
            if self.fail:
                return False
            return super().deliver(card_id, recipient, code, expires_at)

    buyer = uuid4()
    order = flow.place(buyer, quantity=1)
    provider = FlakyDelivery(flow.factory, flow.clock)
    flow.workflow.cards = CardService(flow.factory, provider, flow.clock)
    flow.payment.simulate(payment_terms(order), Outcome.SUCCESS)
    flow.drain()
    issued = flow.cards.list_cards(buyer)[0]
    assert issued.status == CardStatus.ISSUED
    provider.fail = False
    flow.drain()
    delivered = flow.cards.list_cards(buyer)[0]
    assert delivered.card_id == issued.card_id and delivered.code == issued.code
    assert delivered.status == CardStatus.DELIVERED
    saved = flow.ordering.get_order(buyer, order.terms.order_id)
    assert saved.status == OrderStatus.FULFILLED
    assert flow.loyalty.get_account(buyer).balance == 100


def test_retry_refund_after_temporary_failure(flow: Fixture) -> None:
    class FlakyRefund(SimulatedGateway):
        fail = True

        def refund(self, payment_id: UUID, amount: Money) -> bool:
            if self.fail:
                return False
            return super().refund(payment_id, amount)

    buyer = uuid4()
    order = flow.place(buyer)
    terms = payment_terms(order)
    provider = FlakyRefund(flow.factory)
    service = PaymentService(flow.factory, provider, flow.clock)
    flow.workflow.payment = service
    service.simulate(terms, Outcome.SUCCESS)
    flow.ordering.cancel_order(buyer, terms.order_id)
    flow.drain()
    assert service.get(terms.payment_id).status == PaymentStatus.REFUND_PENDING
    provider.fail = False
    flow.drain()
    assert service.get(terms.payment_id).status == PaymentStatus.REFUNDED
    assert flow.cards.list_cards(buyer) == []
    assert flow.loyalty.get_account(buyer).balance == 0


def test_concurrent_same_key_reuses_discounted_order(flow: Fixture) -> None:
    buyer = uuid4()
    flow.loyalty.settle_paid(buyer, uuid4(), 0, Money(30000))
    product = flow.catalog.create_product(ProductData("Demo", 10000, 11000))
    cart = flow.ordering.replace_cart(
        buyer, 0, [LineRequest(product.product_id, 1, 1, "recipient@example.com")]
    )
    barrier = Barrier(2)

    def checkout(_: int) -> UUID:
        barrier.wait(timeout=5)
        order = flow.ordering.checkout(buyer, cart.revision, "same-key", 100)
        return order.terms.order_id

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(checkout, [0, 1]))
    assert ids[0] == ids[1]
    assert len(flow.ordering.list_orders(buyer)) == 1
    assert flow.loyalty.get_account(buyer).reserved == 100
