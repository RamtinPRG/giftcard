"""At-least-once dispatcher and recovery loop; no cross-context model writes."""

import asyncio
import logging
from typing import cast
from uuid import UUID

from sqlalchemy import Table
from sqlalchemy.orm import Session, sessionmaker

from giftcard.cards.application.service import CardService
from giftcard.cards.domain.model import CardStatus, CardTerms
from giftcard.cards.infrastructure.models import CardEventRow
from giftcard.integration.outbox import Envelope, Outbox
from giftcard.loyalty.contracts import LoyaltyCommands
from giftcard.ordering.application.service import OrderingService
from giftcard.ordering.infrastructure.models import OrderingEventRow
from giftcard.payment.application.service import PaymentService
from giftcard.payment.domain.model import PaymentStatus, PaymentTerms
from giftcard.payment.infrastructure.models import PaymentEventRow
from giftcard.shared.domain.clock import Clock
from giftcard.shared.domain.errors import InvariantViolation
from giftcard.shared.domain.money import Money

logger = logging.getLogger(__name__)


def _uuid(payload: dict[str, object], key: str) -> UUID:
    value = payload[key]
    if not isinstance(value, str):
        raise InvariantViolation("Invalid event identifier")
    return UUID(value)


def _integer(payload: dict[str, object], key: str) -> int:
    value = payload[key]
    if type(value) is not int:
        raise InvariantViolation("Invalid event integer")
    return value


def _amount(payload: dict[str, object], key: str) -> Money:
    if payload.get("currency") != "EUR":
        raise InvariantViolation("Unsupported event currency")
    return Money(_integer(payload, key))


class Workflow:
    def __init__(
        self,
        factory: sessionmaker[Session],
        ordering: OrderingService,
        payment: PaymentService,
        cards: CardService,
        loyalty: LoyaltyCommands,
        clock: Clock,
    ) -> None:
        self.ordering = ordering
        self.payment = payment
        self.cards = cards
        self.loyalty = loyalty
        # Only the composition layer sees all three outbox adapters. No context
        # imports another context's persistence models or changes its aggregates.
        self.outboxes = (
            Outbox(factory, cast(Table, OrderingEventRow.__table__), clock),
            Outbox(factory, cast(Table, PaymentEventRow.__table__), clock),
            Outbox(factory, cast(Table, CardEventRow.__table__), clock),
        )

    def _paid(self, payload: dict[str, object]) -> bool:
        order_id = _uuid(payload, "order_id")
        customer_id = _uuid(payload, "customer_id")
        points = _integer(payload, "reserved_points")
        payable = _amount(payload, "payable_cents")
        complete = True
        # These are independent consumers. Failure of either must not prevent
        # the other from running. Replaying a completed consumer is harmless.
        try:
            self.loyalty.settle_paid(customer_id, order_id, points, payable)
        except Exception as exc:
            logger.warning(
                "Loyalty settlement retry: %s (%s)", order_id, type(exc).__name__
            )
            complete = False
        lines = cast(list[dict[str, object]], payload["lines"])
        for line in lines:
            item_id = _uuid(line, "order_item_id")
            for unit_index in range(_integer(line, "quantity")):
                try:
                    recipient = line["recipient"]
                    if not isinstance(recipient, str):
                        raise InvariantViolation("Invalid recipient in paid event")
                    card = self.cards.issue(
                        CardTerms(
                            order_id,
                            customer_id,
                            item_id,
                            unit_index,
                            _uuid(line, "product_id"),
                            Money(_integer(line, "denomination_cents")),
                            recipient,
                        )
                    )
                    card = self.cards.deliver(card.card_id)
                    if card.status == CardStatus.EXPIRED:
                        if card.delivered_at is None:
                            self.ordering.record_delivery_expired(
                                order_id, item_id, unit_index
                            )
                    elif card.status != CardStatus.DELIVERED:
                        complete = False
                except Exception as exc:
                    logger.warning(
                        "Card fulfillment retry: %s (%s)", order_id, type(exc).__name__
                    )
                    complete = False
        return complete

    def handle(self, event: Envelope) -> bool:
        if event.schema_version != 1:
            raise InvariantViolation("Unsupported event version")
        payload = event.payload
        kind = event.event_type
        if kind == "OrderPlaced":
            order_id = _uuid(payload, "order_id")
            customer_id = _uuid(payload, "customer_id")
            request = self.ordering.get_payment_request(customer_id, order_id)
            if request.payment_id != _uuid(
                payload, "payment_id"
            ) or request.amount != _amount(payload, "payable_cents"):
                raise InvariantViolation("Placed event does not match order")
            if request.payable:
                self.payment.initiate(
                    PaymentTerms(
                        request.payment_id, order_id, customer_id, request.amount
                    )
                )
        elif kind == "OrderCancelled":
            self.loyalty.release(
                _uuid(payload, "customer_id"), _uuid(payload, "order_id")
            )
        elif kind in {"PaymentSucceeded", "PaymentFailed"}:
            order_id = _uuid(payload, "order_id")
            payment_id = _uuid(payload, "payment_id")
            refund = self.ordering.accept_payment_result(
                order_id,
                payment_id,
                _amount(payload, "amount_cents"),
                succeeded=kind == "PaymentSucceeded",
            )
            if refund:
                # Persisted RefundPending is retried by the next recovery pass.
                self.payment.refund(payment_id, order_id)
        elif kind == "OrderPaid":
            return self._paid(payload)
        elif kind == "GiftCardDelivered":
            self.ordering.record_card_delivery(
                _uuid(payload, "order_id"),
                _uuid(payload, "order_item_id"),
                _integer(payload, "unit_index"),
            )
        elif kind not in {"GiftCardIssued", "PaymentRefunded"}:
            raise InvariantViolation("Unknown event type")
        # Facts with no current consumers are deliberately acknowledged.
        return True

    def dispatch(self) -> None:
        for outbox in self.outboxes:
            for event in outbox.pending():
                try:
                    if self.handle(event):
                        outbox.acknowledge(event.event_id)
                except Exception as exc:
                    # No payloads, recipient addresses, codes or credentials in logs.
                    logger.warning(
                        "Event retry: %s %s (%s)",
                        event.event_type,
                        event.event_id,
                        type(exc).__name__,
                    )

    def tick(self) -> None:
        for intent_id, status in self.ordering.pending_checkouts():
            try:
                if status == "aborted":
                    self.ordering.release_aborted_checkout(intent_id)
                else:
                    self.ordering.resume_checkout(intent_id)
            except Exception as exc:
                logger.warning("Checkout retry: %s (%s)", intent_id, type(exc).__name__)
        for payment in self.payment.pending_work():
            terms = payment.terms
            try:
                if payment.status == PaymentStatus.REFUND_PENDING:
                    self.payment.refund(terms.payment_id, terms.order_id)
                else:
                    self.payment.reconcile(terms.payment_id)
            except Exception as exc:
                logger.warning(
                    "Payment retry: %s (%s)", terms.payment_id, type(exc).__name__
                )
        self.ordering.expire_pending_orders()
        self.dispatch()


async def run_worker(workflow: Workflow, stop: asyncio.Event) -> None:
    """Run one recovery pass at a time; shutdown waits for the current pass."""
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=0.5)
        except TimeoutError:
            try:
                await asyncio.to_thread(workflow.tick)
            except Exception as exc:
                logger.warning("Workflow pass failed (%s)", type(exc).__name__)
