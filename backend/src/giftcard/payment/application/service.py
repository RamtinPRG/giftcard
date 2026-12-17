"""Payment use cases; never hold a transaction across provider calls."""

from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, sessionmaker

from giftcard.payment.application.ports import PaymentGateway
from giftcard.payment.domain.model import (
    GatewayResult,
    Outcome,
    Payment,
    PaymentStatus,
    PaymentTerms,
)
from giftcard.payment.infrastructure.models import PaymentEventRow, PaymentRow
from giftcard.shared.domain.clock import Clock, as_utc
from giftcard.shared.domain.errors import DomainError, InvariantViolation
from giftcard.shared.domain.identifiers import new_id
from giftcard.shared.domain.money import Money
from giftcard.shared.infrastructure.database import transaction


class PaymentNotFound(DomainError):
    pass


def _load(row: PaymentRow) -> Payment:
    return Payment(
        PaymentTerms(row.id, row.order_id, row.customer_id, Money(row.amount_cents)),
        PaymentStatus(row.status),
        row.reference,
    )


def _save(row: PaymentRow, payment: Payment) -> None:
    row.status = payment.status.value
    row.reference = payment.reference


class PaymentService:
    def __init__(
        self, factory: sessionmaker[Session], gateway: PaymentGateway, clock: Clock
    ) -> None:
        self._factory = factory
        self._gateway = gateway
        self._clock = clock

    def initiate(self, terms: PaymentTerms) -> Payment:
        """Persist charge intent before any external operation."""
        with transaction(self._factory) as session:
            session.execute(
                insert(PaymentRow)
                .values(
                    id=terms.payment_id,
                    order_id=terms.order_id,
                    customer_id=terms.customer_id,
                    amount_cents=terms.amount.cents,
                    status=PaymentStatus.PENDING.value,
                    reference=None,
                )
                .on_conflict_do_nothing()
            )
            row = session.get(PaymentRow, terms.payment_id)
            if row is None or _load(row).terms != terms:
                raise InvariantViolation("Conflicting payment intent")
            return _load(row)

    def get(self, payment_id: UUID, customer_id: UUID | None = None) -> Payment:
        with self._factory() as session:
            row = session.get(PaymentRow, payment_id)
            if row is None or (
                customer_id is not None and row.customer_id != customer_id
            ):
                raise PaymentNotFound("Payment not found")
            return _load(row)

    def _lock(self, session: Session, payment_id: UUID) -> PaymentRow:
        row = session.scalars(
            update(PaymentRow)
            .where(PaymentRow.id == payment_id)
            .values(status=PaymentRow.status)
            .returning(PaymentRow)
        ).one_or_none()
        if row is None:
            raise PaymentNotFound("Payment not found")
        return row

    def _event(self, session: Session, payment: Payment, event_type: str) -> None:
        terms = payment.terms
        session.add(
            PaymentEventRow(
                event_id=new_id(),
                aggregate_id=terms.payment_id,
                event_type=event_type,
                schema_version=1,
                occurred_at=as_utc(self._clock.now()).isoformat(),
                payload={
                    "payment_id": str(terms.payment_id),
                    "order_id": str(terms.order_id),
                    "amount_cents": terms.amount.cents,
                    "currency": terms.amount.currency,
                    "provider_reference": payment.reference,
                },
                published_at=None,
            )
        )

    def record_result(self, payment_id: UUID, result: GatewayResult) -> Payment:
        with transaction(self._factory) as session:
            row = self._lock(session, payment_id)
            payment = _load(row)
            if payment.record_result(result):
                _save(row, payment)
                self._event(
                    session,
                    payment,
                    "PaymentSucceeded"
                    if payment.status == PaymentStatus.SUCCEEDED
                    else "PaymentFailed",
                )
            return payment

    def simulate(self, terms: PaymentTerms, outcome: Outcome) -> Payment:
        payment = self.initiate(terms)
        if payment.status != PaymentStatus.PENDING:
            return payment
        # No Payment transaction is open here; a crash is recoverable by query.
        try:
            result = self._gateway.charge(terms, outcome)
        except TimeoutError:
            return self.get(terms.payment_id)
        return self.record_result(terms.payment_id, result)

    def reconcile(self, payment_id: UUID) -> Payment:
        payment = self.get(payment_id)
        if payment.status != PaymentStatus.PENDING:
            return payment
        try:
            result = self._gateway.query(payment.terms)
        except TimeoutError:
            return payment
        return self.record_result(payment_id, result)

    def refund(self, payment_id: UUID, order_id: UUID) -> Payment:
        """Internal command; Ordering must authorize the refund, never HTTP clients."""
        with transaction(self._factory) as session:
            row = self._lock(session, payment_id)
            payment = _load(row)
            if payment.terms.order_id != order_id:
                raise InvariantViolation("Refund does not match order")
            if payment.request_refund():
                _save(row, payment)
            if payment.status == PaymentStatus.REFUNDED:
                return payment
        try:
            confirmed = self._gateway.refund(payment_id, payment.terms.amount)
        except TimeoutError:
            confirmed = False
        if not confirmed:
            return self.get(payment_id)
        with transaction(self._factory) as session:
            row = self._lock(session, payment_id)
            payment = _load(row)
            if payment.confirm_refund():
                _save(row, payment)
                self._event(session, payment, "PaymentRefunded")
            return payment

    def pending_work(self) -> list[Payment]:
        """Return pending charges/refunds for the application reconciler."""
        with self._factory() as session:
            rows = session.scalars(
                select(PaymentRow).where(
                    PaymentRow.status.in_(
                        [
                            PaymentStatus.PENDING.value,
                            PaymentStatus.REFUND_PENDING.value,
                        ]
                    )
                )
            )
            return [_load(row) for row in rows]
