"""Durable fake gateway; a separate transaction simulates a provider boundary."""

from uuid import UUID

from sqlalchemy import update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, sessionmaker

from giftcard.payment.domain.model import GatewayResult, Outcome, PaymentTerms
from giftcard.payment.infrastructure.models import ProviderRow
from giftcard.shared.domain.errors import InvariantViolation
from giftcard.shared.domain.money import Money
from giftcard.shared.infrastructure.database import transaction


def _result(row: ProviderRow) -> GatewayResult:
    outcome = Outcome(row.outcome)
    reference = None if outcome == Outcome.UNKNOWN else f"demo-{row.payment_id}"
    return GatewayResult(row.payment_id, Money(row.amount_cents), outcome, reference)


class SimulatedGateway:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory

    def charge(self, terms: PaymentTerms, outcome: Outcome) -> GatewayResult:
        with transaction(self._factory) as session:
            # First write acquires the SQLite writer lock. One stable key per charge.
            session.execute(
                insert(ProviderRow)
                .values(
                    payment_id=terms.payment_id,
                    amount_cents=terms.amount.cents,
                    outcome=Outcome.UNKNOWN.value,
                    refunded=False,
                )
                .on_conflict_do_nothing()
            )
            row = session.get(ProviderRow, terms.payment_id)
            assert row is not None
            if row.amount_cents != terms.amount.cents:
                raise InvariantViolation("Provider key reused for a different amount")
            # Once definitive, the outcome cannot be changed by a retry.
            if row.outcome == Outcome.UNKNOWN and outcome != Outcome.UNKNOWN:
                row.outcome = outcome.value
            return _result(row)

    def query(self, terms: PaymentTerms) -> GatewayResult:
        with self._factory() as session:
            row = session.get(ProviderRow, terms.payment_id)
            if row is None:
                return GatewayResult(terms.payment_id, terms.amount, Outcome.UNKNOWN)
            if row.amount_cents != terms.amount.cents:
                raise InvariantViolation("Provider amount mismatch")
            return _result(row)

    def refund(self, payment_id: UUID, amount: Money) -> bool:
        with transaction(self._factory) as session:
            # One full refund per charge; repeating the request is a no-op.
            row = session.scalars(
                update(ProviderRow)
                .where(
                    ProviderRow.payment_id == payment_id,
                    ProviderRow.amount_cents == amount.cents,
                    ProviderRow.outcome == Outcome.SUCCESS.value,
                )
                .values(refunded=True)
                .returning(ProviderRow)
            ).one_or_none()
            return row is not None
