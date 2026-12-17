from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session, sessionmaker

from giftcard.cards.application.service import CardService
from giftcard.cards.domain.model import VALIDITY, CardStatus, CardTerms
from giftcard.cards.infrastructure.delivery import SimulatedEmailDelivery
from giftcard.cards.infrastructure.models import CardEventRow, CardRow, DeliveryRow
from giftcard.config import BACKEND_DIR, Settings
from giftcard.identity.service import IdentityService
from giftcard.main import create_app
from giftcard.shared.domain.errors import InvariantViolation
from giftcard.shared.domain.money import Money
from giftcard.shared.infrastructure.database import (
    create_database_engine,
    create_session_factory,
)

Factory = sessionmaker[Session]


@dataclass
class MutableClock:
    current: datetime = datetime(2026, 12, 17, tzinfo=UTC)

    def now(self) -> datetime:
        return self.current


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Factory]:
    url = f"sqlite:///{tmp_path / 'cards.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(Config(str(BACKEND_DIR / "alembic.ini")), "head")
    engine = create_database_engine(Settings(database_url=url))
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


def terms() -> CardTerms:
    return CardTerms(
        uuid4(), uuid4(), uuid4(), 0, uuid4(), Money(5000), "recipient@example.com"
    )


def test_unique_cards_and_repeat_issuance(db: Factory) -> None:
    t = terms()
    clock = MutableClock()
    service = CardService(db, SimulatedEmailDelivery(db, clock), clock)
    pending = service.request_issuance(t)
    assert pending.status == CardStatus.PENDING_ISSUANCE
    cards = [service.issue(replace(t, unit_index=i)) for i in range(3)]
    assert cards[0].card_id == pending.card_id
    assert len({c.code for c in cards}) == 3
    assert service.issue(t) == cards[0]
    with pytest.raises(InvariantViolation):
        service.issue(replace(t, recipient="different@example.com"))
    with db() as session:
        events = list(session.scalars(select(CardEventRow)))
        assert len(events) == 3
        assert all(e.event_type == "GiftCardIssued" for e in events)
        assert all(
            "code" not in e.payload and "recipient" not in e.payload for e in events
        )


def test_provider_commit_then_timeout_retries_without_duplicate_delivery(
    db: Factory,
) -> None:
    clock = MutableClock()

    class TimeoutAfterDelivery(SimulatedEmailDelivery):
        def deliver(
            self, card_id: UUID, recipient: str, code: str, expires_at: datetime
        ) -> bool:
            assert super().deliver(card_id, recipient, code, expires_at)
            raise TimeoutError

    service = CardService(db, TimeoutAfterDelivery(db, clock), clock)
    card = service.issue(terms())
    assert service.deliver(card.card_id).status == CardStatus.ISSUED
    restarted = CardService(db, SimulatedEmailDelivery(db, clock), clock)
    assert restarted.deliver(card.card_id).status == CardStatus.DELIVERED
    assert restarted.deliver(card.card_id).code == card.code
    with db() as session:
        assert len(list(session.scalars(select(DeliveryRow)))) == 1
        events = list(session.scalars(select(CardEventRow)))
        delivered = [e for e in events if e.event_type == "GiftCardDelivered"]
        assert len(delivered) == 1
        assert delivered[0].payload == {
            "gift_card_id": str(card.card_id),
            "order_id": str(card.terms.order_id),
            "order_item_id": str(card.terms.order_item_id),
            "unit_index": 0,
        }
        assert delivered[0].published_at is None


def test_expired_card_is_never_delivered(db: Factory) -> None:
    clock = MutableClock()
    service = CardService(db, SimulatedEmailDelivery(db, clock), clock)
    card = service.issue(terms())
    clock.current += VALIDITY
    assert service.get(card.card_id).status == CardStatus.EXPIRED
    assert service.deliver(card.card_id).status == CardStatus.EXPIRED
    assert service.issue(card.terms).status == CardStatus.EXPIRED
    with db() as session:
        assert list(session.scalars(select(DeliveryRow))) == []


def test_late_delivery_confirmation_does_not_reactivate(db: Factory) -> None:
    clock = MutableClock()

    class LateProvider(SimulatedEmailDelivery):
        def deliver(
            self, card_id: UUID, recipient: str, code: str, expires_at: datetime
        ) -> bool:
            result = super().deliver(card_id, recipient, code, expires_at)
            clock.current = expires_at
            return result

    service = CardService(db, LateProvider(db, clock), clock)
    card = service.issue(terms())
    assert service.deliver(card.card_id).status == CardStatus.EXPIRED
    with db() as session:
        assert list(session.scalars(select(CardEventRow.event_type))) == [
            "GiftCardIssued"
        ]


def test_concurrent_issue_and_delivery(db: Factory) -> None:
    clock = MutableClock()
    service = CardService(db, SimulatedEmailDelivery(db, clock), clock)
    t = terms()
    barrier = Barrier(2)

    def run(_: int) -> UUID:
        barrier.wait(timeout=5)
        card = service.issue(t)
        return service.deliver(card.card_id).card_id

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(run, range(2)))
    assert ids[0] == ids[1]
    with db() as session:
        assert len(list(session.scalars(select(CardRow)))) == 1
        assert len(list(session.scalars(select(DeliveryRow)))) == 1
        assert len(list(session.scalars(select(CardEventRow)))) == 2


def test_customer_card_visibility(db: Factory) -> None:
    clock = MutableClock()
    identity = IdentityService(db, clock)
    password = "a secure test password"
    owner = identity.register("owner@example.com", password)
    identity.register("other@example.com", password)
    owner_token = identity.login("owner@example.com", password).token
    other_token = identity.login("other@example.com", password).token
    owner_header = {"Authorization": f"Bearer {owner_token}"}
    other_header = {"Authorization": f"Bearer {other_token}"}
    service = CardService(db, SimulatedEmailDelivery(db, clock), clock)
    card = service.issue(replace(terms(), customer_id=owner.user_id))
    with TestClient(create_app(Settings(), clock)) as client:
        path = f"/cards/{card.card_id}"
        assert client.get(path).status_code == 401
        assert client.get(path, headers=other_header).status_code == 404
        assert client.get("/cards", headers=other_header).json() == []
        assert client.get(path, headers=owner_header).json()["code"] is None
        service.deliver(card.card_id)
        response = client.get(path, headers=owner_header)
        assert response.json()["code"] == card.code
        assert response.headers["cache-control"] == "no-store"
        assert len(client.get("/cards", headers=owner_header).json()) == 1
        clock.current += timedelta(days=365)
        token = identity.login("owner@example.com", password).token
        owner_header = {"Authorization": f"Bearer {token}"}
        assert client.get(path, headers=owner_header).json()["code"] is None
        assert client.post("/cards", json={}, headers=owner_header).status_code == 405


def test_cards_migration_matches_models_and_downgrades(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.upgrade(config, "0004_payment")
    command.upgrade(config, "head")
    command.check(config)
    command.downgrade(config, "0004_payment")
    engine = create_database_engine(Settings(database_url=url))
    try:
        tables = inspect(engine).get_table_names()
        assert "cards_gift_cards" not in tables
        assert "cards_outbox" not in tables
        assert "cards_simulated_delivery" not in tables
        assert "payment_attempts" in tables
    finally:
        engine.dispose()
