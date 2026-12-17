"""Internal issuance/delivery commands and customer-owned read operations."""

from datetime import datetime
from secrets import token_urlsafe
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, sessionmaker

from giftcard.cards.application.ports import EmailDelivery
from giftcard.cards.domain.model import CardStatus, CardTerms, GiftCard
from giftcard.cards.infrastructure.models import CardEventRow, CardRow
from giftcard.shared.domain.clock import Clock, as_utc
from giftcard.shared.domain.errors import (
    DomainError,
    InvalidTransition,
    InvariantViolation,
)
from giftcard.shared.domain.identifiers import new_id
from giftcard.shared.domain.money import Money
from giftcard.shared.infrastructure.database import transaction


class CardNotFound(DomainError):
    pass


def _load(row: CardRow) -> GiftCard:
    return GiftCard(
        row.id,
        CardTerms(
            row.order_id,
            row.customer_id,
            row.order_item_id,
            row.unit_index,
            row.product_id,
            Money(row.denomination_cents),
            row.recipient,
        ),
        CardStatus(row.status),
        row.code,
        datetime.fromisoformat(row.issued_at) if row.issued_at else None,
        datetime.fromisoformat(row.delivered_at) if row.delivered_at else None,
    )


def _save(row: CardRow, card: GiftCard) -> None:
    row.status = card.status.value
    row.code = card.code
    row.issued_at = card.issued_at.isoformat() if card.issued_at else None
    row.delivered_at = card.delivered_at.isoformat() if card.delivered_at else None


class CardService:
    def __init__(
        self, factory: sessionmaker[Session], delivery: EmailDelivery, clock: Clock
    ) -> None:
        self._factory = factory
        self._delivery = delivery
        self._clock = clock

    def request_issuance(self, terms: CardTerms) -> GiftCard:
        """Internal command from trusted OrderPaid handling, never an HTTP endpoint."""
        with transaction(self._factory) as session:
            session.execute(
                insert(CardRow)
                .values(
                    id=new_id(),
                    order_id=terms.order_id,
                    customer_id=terms.customer_id,
                    order_item_id=terms.order_item_id,
                    unit_index=terms.unit_index,
                    product_id=terms.product_id,
                    denomination_cents=terms.denomination.cents,
                    recipient=terms.recipient,
                    status=CardStatus.PENDING_ISSUANCE.value,
                    code=None,
                    issued_at=None,
                    delivered_at=None,
                )
                .on_conflict_do_nothing(
                    index_elements=[CardRow.order_item_id, CardRow.unit_index]
                )
            )
            row = session.scalar(
                select(CardRow).where(
                    CardRow.order_item_id == terms.order_item_id,
                    CardRow.unit_index == terms.unit_index,
                )
            )
            assert row is not None
            card = _load(row)
            if card.terms != terms:
                raise InvariantViolation("Conflicting card issuance intent")
            return card

    def _lock(self, session: Session, card_id: UUID) -> CardRow:
        row = session.scalars(
            update(CardRow)
            .where(CardRow.id == card_id)
            .values(status=CardRow.status)
            .returning(CardRow)
        ).one_or_none()
        if row is None:
            raise CardNotFound("Gift card not found")
        return row

    def _event(self, session: Session, card: GiftCard, event_type: str) -> None:
        terms = card.terms
        session.add(
            CardEventRow(
                event_id=new_id(),
                aggregate_id=card.card_id,
                event_type=event_type,
                schema_version=1,
                occurred_at=as_utc(self._clock.now()).isoformat(),
                payload={
                    "gift_card_id": str(card.card_id),
                    "order_id": str(terms.order_id),
                    "order_item_id": str(terms.order_item_id),
                    "unit_index": terms.unit_index,
                },
                published_at=None,
            )
        )

    def issue(self, terms: CardTerms) -> GiftCard:
        pending = self.request_issuance(terms)
        with transaction(self._factory) as session:
            row = self._lock(session, pending.card_id)
            card = _load(row)
            now = self._clock.now()
            if card.issue("DEMO-" + token_urlsafe(32), now):
                _save(row, card)
                self._event(session, card, "GiftCardIssued")
            elif card.expire(now):
                _save(row, card)
            return card

    def deliver(self, card_id: UUID) -> GiftCard:
        with transaction(self._factory) as session:
            row = self._lock(session, card_id)
            card = _load(row)
            if card.expire(self._clock.now()):
                _save(row, card)
            if card.status in {CardStatus.EXPIRED, CardStatus.DELIVERED}:
                return card
            if card.status != CardStatus.ISSUED:
                raise InvalidTransition("Card must be issued before delivery")
        # No Cards transaction is open during the provider call. If the provider
        # succeeds and the process crashes, retry with the same card ID and code.
        assert card.code is not None and card.expires_at is not None
        try:
            confirmed = self._delivery.deliver(
                card.card_id, card.terms.recipient, card.code, card.expires_at
            )
        except TimeoutError:
            confirmed = False
        with transaction(self._factory) as session:
            row = self._lock(session, card_id)
            card = _load(row)
            now = self._clock.now()
            if card.expire(now):
                _save(row, card)
            elif confirmed and card.status == CardStatus.ISSUED:
                card.confirm_delivery(now)
                _save(row, card)
                self._event(session, card, "GiftCardDelivered")
            return card

    def get(self, card_id: UUID, customer_id: UUID | None = None) -> GiftCard:
        with self._factory() as session:
            row = session.get(CardRow, card_id)
            if row is None or (
                customer_id is not None and row.customer_id != customer_id
            ):
                raise CardNotFound("Gift card not found")
            card = _load(row)
            card.expire(self._clock.now())
            return card

    def list_cards(self, customer_id: UUID) -> list[GiftCard]:
        with self._factory() as session:
            rows = session.scalars(
                select(CardRow)
                .where(CardRow.customer_id == customer_id)
                .order_by(CardRow.order_id, CardRow.order_item_id, CardRow.unit_index)
            )
            cards = [_load(row) for row in rows]
            now = self._clock.now()
            for card in cards:
                card.expire(now)
            return cards
