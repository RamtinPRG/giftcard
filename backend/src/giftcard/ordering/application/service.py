"""Ordering use cases, isolated from HTTP and Catalog's persistence model."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from giftcard.catalog.contracts import PriceQuote, PriceQuoteReader, ProductNotFound
from giftcard.ordering.contracts import PaymentRequest
from giftcard.ordering.domain.events import OrderCancelled, OrderPlaced
from giftcard.ordering.domain.model import MAX_LINES, Cart, Line, Order, OrderStatus
from giftcard.ordering.infrastructure import repository as repo
from giftcard.ordering.infrastructure.models import OrderRow
from giftcard.shared.domain.clock import Clock, as_utc
from giftcard.shared.domain.errors import DomainError, InvariantViolation
from giftcard.shared.domain.identifiers import new_id
from giftcard.shared.domain.money import Money
from giftcard.shared.infrastructure.database import transaction

_email: TypeAdapter[EmailStr] = TypeAdapter(EmailStr)


class CartConflict(DomainError):
    pass


class OrderNotFound(DomainError):
    pass


class QuoteConflict(DomainError):
    def __init__(self, quotes: dict[UUID, PriceQuote]) -> None:
        super().__init__("Product quote changed or is unavailable; review cart")
        self.quotes = quotes


@dataclass(frozen=True, slots=True)
class LineRequest:
    product_id: UUID
    version: int
    quantity: int
    recipient: str


def _recipient(value: str) -> str:
    if len(value) > 320 or "<" in value or ">" in value:
        raise InvariantViolation("Invalid recipient address")
    try:
        # Preserve local-part case; this is a delivery address, not an account ID.
        return str(_email.validate_python(value))
    except ValidationError as exc:
        raise InvariantViolation("Invalid recipient address") from exc


class OrderingService:
    def __init__(
        self, factory: sessionmaker[Session], catalog: PriceQuoteReader, clock: Clock
    ) -> None:
        self._factory = factory
        self._catalog = catalog
        self._clock = clock

    def get_cart(self, customer_id: UUID) -> Cart:
        with self._factory() as session:
            return repo.read_cart(session, customer_id)

    def _quotes(self, items: list[tuple[UUID, int]]) -> dict[UUID, PriceQuote]:
        # Catalog returns a consistent batch read. No Catalog ORM objects cross
        # the boundary. This local read does not perform an external call.
        try:
            quotes = self._catalog.get_price_quotes([pid for pid, _ in items])
        except ProductNotFound as exc:
            raise QuoteConflict({}) from exc
        if any(
            not quotes[pid].active or quotes[pid].version != version
            for pid, version in items
        ):
            raise QuoteConflict(quotes)
        return quotes

    def replace_cart(
        self, customer_id: UUID, expected_revision: int, lines: list[LineRequest]
    ) -> Cart:
        if len(lines) > MAX_LINES:
            raise InvariantViolation("Too many cart lines")
        recipients = [_recipient(line.recipient) for line in lines]
        with transaction(self._factory) as session:
            cart = repo.lock_cart(session, customer_id)
            if cart.revision != expected_revision:
                raise CartConflict("Cart revision changed; reload cart")
            quotes = self._quotes([(line.product_id, line.version) for line in lines])
            snapshots = tuple(
                Line(
                    new_id(),
                    line.product_id,
                    line.version,
                    Money(quotes[line.product_id].price_cents),
                    Money(quotes[line.product_id].denomination_cents),
                    line.quantity,
                    recipient,
                )
                for line, recipient in zip(lines, recipients, strict=True)
            )
            updated = cart.replace(snapshots)
            repo.save_cart(session, updated)
            return updated

    def checkout(
        self,
        customer_id: UUID,
        expected_revision: int,
        request_key: str,
        reserved_points: int = 0,
    ) -> Order:
        if not 1 <= len(request_key) <= 128 or not request_key.strip():
            raise InvariantViolation("Invalid idempotency key")
        if type(reserved_points) is not int or reserved_points != 0:
            raise InvariantViolation("Loyalty redemption is not implemented yet")
        with transaction(self._factory) as session:
            cart = repo.lock_cart(session, customer_id)
            previous = repo.by_request(session, customer_id, request_key)
            if previous is not None:
                if previous.cart_revision != expected_revision:
                    raise CartConflict("Idempotency key reused for different checkout")
                order = repo.load_order(previous)
                self._expire(session, previous, order, self._clock.now())
                return order
            if cart.revision != expected_revision:
                raise CartConflict("Cart revision changed; reload cart")
            if not cart.lines:
                raise InvariantViolation("Cannot place an empty order")
            self._quotes([(line.product_id, line.version) for line in cart.lines])
            now = as_utc(self._clock.now())
            order = Order.place(cart, now)
            repo.save_new_order(session, order, request_key)
            repo.append_event(session, OrderPlaced(occurred_at=now, terms=order.terms))
            # Same transaction: no abandoned zero-discount checkout or lost event.
            repo.save_cart(session, cart.replace(()))
            return order

    def _expire(
        self, session: Session, row: OrderRow, order: Order, now: datetime
    ) -> None:
        if order.expire(now):
            self._save_cancelled(session, row, order, now)

    def _save_cancelled(
        self, session: Session, row: OrderRow, order: Order, now: datetime
    ) -> None:
        repo.save_state(row, order)
        assert order.cancellation_reason is not None
        repo.append_event(
            session,
            OrderCancelled(
                occurred_at=now,
                terms=order.terms,
                reason=order.cancellation_reason,
            ),
        )

    def _owned(self, session: Session, customer_id: UUID, order_id: UUID) -> OrderRow:
        row = session.get(OrderRow, order_id)
        if row is None or row.customer_id != customer_id:
            raise OrderNotFound("Order not found")
        return row

    def get_order(self, customer_id: UUID, order_id: UUID) -> Order:
        with transaction(self._factory) as session:
            repo.lock_cart(session, customer_id)
            row = self._owned(session, customer_id, order_id)
            order = repo.load_order(row)
            self._expire(session, row, order, self._clock.now())
            return order

    def list_orders(self, customer_id: UUID) -> list[Order]:
        with transaction(self._factory) as session:
            repo.lock_cart(session, customer_id)
            rows = session.scalars(
                select(OrderRow)
                .where(
                    OrderRow.customer_id == customer_id,
                )
                .order_by(OrderRow.placed_at.desc(), OrderRow.id)
            ).all()
            orders = []
            now = self._clock.now()
            for row in rows:
                order = repo.load_order(row)
                self._expire(session, row, order, now)
                orders.append(order)
            return orders

    def cancel_order(self, customer_id: UUID, order_id: UUID) -> Order:
        with transaction(self._factory) as session:
            repo.lock_cart(session, customer_id)
            row = self._owned(session, customer_id, order_id)
            order = repo.load_order(row)
            now = self._clock.now()
            self._expire(session, row, order, now)
            if order.cancel("customer_cancelled"):
                self._save_cancelled(session, row, order, now)
            return order

    def get_payment_request(self, customer_id: UUID, order_id: UUID) -> PaymentRequest:
        order = self.get_order(customer_id, order_id)
        terms = order.terms
        return PaymentRequest(
            terms.order_id,
            terms.payment_id,
            terms.customer_id,
            terms.payable,
            order.status == OrderStatus.PENDING_PAYMENT,
        )
