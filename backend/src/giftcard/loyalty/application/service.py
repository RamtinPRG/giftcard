"""Loyalty transactions and read operations; no cross-context writes."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, sessionmaker

from giftcard.loyalty.contracts import ReservationQuote
from giftcard.loyalty.domain.model import LedgerEntry, LoyaltyAccount, ReservationStatus
from giftcard.loyalty.infrastructure.models import AccountRow, LedgerRow
from giftcard.shared.domain.clock import Clock, as_utc
from giftcard.shared.domain.errors import InvariantViolation
from giftcard.shared.domain.money import Money
from giftcard.shared.infrastructure.database import transaction


def _entry(row: LedgerRow) -> LedgerEntry:
    return LedgerEntry(
        row.order_id,
        row.points,
        Money(row.subtotal_cents) if row.subtotal_cents is not None else None,
        ReservationStatus(row.status),
        row.earned,
        Money(row.payable_cents) if row.payable_cents is not None else None,
    )


def _load(session: Session, customer_id: UUID) -> LoyaltyAccount:
    account = session.get(AccountRow, customer_id)
    if account is None:
        return LoyaltyAccount(customer_id)
    rows = session.scalars(
        select(LedgerRow)
        .where(LedgerRow.customer_id == customer_id)
        .order_by(LedgerRow.updated_at, LedgerRow.order_id)
    )
    return LoyaltyAccount(
        customer_id, account.balance, {row.order_id: _entry(row) for row in rows}
    )


class LoyaltyService:
    def __init__(self, factory: sessionmaker[Session], clock: Clock) -> None:
        self._factory = factory
        self._clock = clock

    def get_account(self, customer_id: UUID) -> LoyaltyAccount:
        with self._factory() as session:
            return _load(session, customer_id)

    def _apply(
        self,
        customer_id: UUID,
        order_id: UUID,
        change: Callable[[LoyaltyAccount], None],
    ) -> None:
        with transaction(self._factory) as session:
            # First statement is a write, serializing balance modifications in
            # SQLite before reading the account. No external calls under lock.
            session.execute(
                insert(AccountRow)
                .values(customer_id=customer_id, balance=0)
                .on_conflict_do_nothing()
            )
            row = session.get(LedgerRow, order_id)
            if row is not None and row.customer_id != customer_id:
                raise InvariantViolation("Order belongs to another loyalty account")
            account = _load(session, customer_id)
            before = account.entries.get(order_id)
            change(account)
            after = account.entries.get(order_id)
            stored = session.get(AccountRow, customer_id)
            assert stored is not None
            stored.balance = account.balance
            if after is None or after == before:
                return
            if row is None:
                row = LedgerRow(order_id=order_id, customer_id=customer_id)
                session.add(row)
            row.points = after.points
            row.subtotal_cents = after.subtotal.cents if after.subtotal else None
            row.status = after.status.value
            row.earned = after.earned
            row.payable_cents = after.payable.cents if after.payable else None
            row.updated_at = as_utc(self._clock.now()).isoformat()

    def reserve(
        self, customer_id: UUID, order_id: UUID, points: int, subtotal: Money
    ) -> ReservationQuote:
        self._apply(
            customer_id,
            order_id,
            lambda account: account.reserve(order_id, points, subtotal),
        )
        return ReservationQuote(order_id, points, Money(points))

    def settle_paid(
        self, customer_id: UUID, order_id: UUID, reserved_points: int, payable: Money
    ) -> None:
        self._apply(
            customer_id,
            order_id,
            lambda account: account.settle_paid(order_id, reserved_points, payable),
        )

    def release(self, customer_id: UUID, order_id: UUID) -> None:
        self._apply(customer_id, order_id, lambda account: account.release(order_id))
