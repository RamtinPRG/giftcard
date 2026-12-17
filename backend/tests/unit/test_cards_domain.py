from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from giftcard.cards.domain.model import VALIDITY, CardStatus, CardTerms, GiftCard
from giftcard.shared.domain.errors import InvalidTransition, InvariantViolation
from giftcard.shared.domain.money import Money

NOW = datetime(2026, 12, 17, tzinfo=UTC)


def new_card() -> GiftCard:
    return GiftCard(
        uuid4(),
        CardTerms(
            uuid4(),
            uuid4(),
            uuid4(),
            0,
            uuid4(),
            Money(5000),
            "recipient@example.com",
        ),
    )


def test_issuance_and_delivery_are_idempotent() -> None:
    card = new_card()
    assert card.status == CardStatus.PENDING_ISSUANCE
    with pytest.raises(InvalidTransition):
        card.confirm_delivery(NOW)
    assert card.issue("DEMO-first", NOW)
    assert not card.issue("DEMO-other", NOW + timedelta(days=1))
    assert card.code == "DEMO-first"
    assert card.expires_at == NOW + VALIDITY
    assert card.confirm_delivery(NOW)
    assert not card.confirm_delivery(NOW + timedelta(seconds=1))
    assert card.delivered_at == NOW


def test_expiration_boundary_and_delivery_timestamp() -> None:
    card = new_card()
    card.issue("demo", NOW)
    assert not card.expire(NOW + VALIDITY - timedelta(microseconds=1))
    with pytest.raises(InvalidTransition):
        card.confirm_delivery(NOW + VALIDITY)
    card.confirm_delivery(NOW + timedelta(days=1))
    assert card.expire(NOW + VALIDITY)
    assert card.status == CardStatus.EXPIRED
    assert card.delivered_at == NOW + timedelta(days=1)
    assert not card.issue("new", NOW + VALIDITY)
    with pytest.raises(InvalidTransition):
        card.confirm_delivery(NOW + VALIDITY)


@pytest.mark.parametrize(
    "changes",
    [
        {"unit_index": -1},
        {"unit_index": True},
        {"denomination": Money(0)},
        {"recipient": "bad"},
    ],
)
def test_invalid_card_terms(changes: dict[str, object]) -> None:
    with pytest.raises(InvariantViolation):
        replace(new_card().terms, **changes)  # type: ignore[arg-type]
