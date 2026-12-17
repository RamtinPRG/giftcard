"""Ordering use cases, isolated from HTTP and Catalog's persistence model."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from giftcard.catalog.contracts import PriceQuote, PriceQuoteReader, ProductNotFound
from giftcard.loyalty.contracts import LoyaltyCommands
from giftcard.ordering.contracts import PaymentRequest
from giftcard.ordering.domain.events import OrderCancelled, OrderPaid, OrderPlaced
from giftcard.ordering.domain.model import (
    MAX_LINES,
    Cart,
    Line,
    Order,
    OrderStatus,
    OrderTerms,
)
from giftcard.ordering.infrastructure import repository as repo
from giftcard.ordering.infrastructure.models import CheckoutIntentRow, OrderRow
from giftcard.shared.domain.clock import Clock, as_utc
from giftcard.shared.domain.errors import (
    DomainError,
    InvalidTransition,
    InvariantViolation,
)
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
        self,
        factory: sessionmaker[Session],
        catalog: PriceQuoteReader,
        clock: Clock,
        loyalty: LoyaltyCommands | None = None,
    ) -> None:
        self._factory = factory
        self._catalog = catalog
        self._clock = clock
        self._loyalty = loyalty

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
        if (
            type(reserved_points) is not int
            or reserved_points < 0
            or reserved_points % 100 != 0
        ):
            raise InvariantViolation("Redeem whole blocks of 100 points")
        if reserved_points and self._loyalty is None:
            raise InvariantViolation("Loyalty service is not configured")
        with transaction(self._factory) as session:
            cart = repo.lock_cart(session, customer_id)
            previous = repo.by_request(session, customer_id, request_key)
            if previous is not None:
                if (
                    previous.cart_revision != expected_revision
                    or previous.reserved_points != reserved_points
                ):
                    raise CartConflict("Idempotency key reused for different checkout")
                order = repo.load_order(previous)
                self._expire(session, previous, order, self._clock.now())
                return order
            intent = session.scalar(
                select(CheckoutIntentRow).where(
                    CheckoutIntentRow.customer_id == customer_id,
                    CheckoutIntentRow.request_key == request_key,
                )
            )
            if intent is not None:
                if (
                    intent.cart_revision != expected_revision
                    or intent.points != reserved_points
                ):
                    raise CartConflict("Idempotency key reused for different checkout")
                intent_id = intent.id
            else:
                if cart.revision != expected_revision:
                    raise CartConflict("Cart revision changed; reload cart")
                claimed = session.scalar(
                    select(CheckoutIntentRow.id).where(
                        CheckoutIntentRow.customer_id == customer_id,
                        CheckoutIntentRow.cart_revision == expected_revision,
                    )
                )
                if claimed is not None:
                    raise CartConflict("Cart revision already claimed for checkout")
                if not cart.lines:
                    raise InvariantViolation("Cannot place an empty order")
                self._quotes([(line.product_id, line.version) for line in cart.lines])
                if reserved_points > cart.subtotal.cents // 5:
                    raise InvariantViolation("Discount exceeds 20% of subtotal")
                if not reserved_points:
                    now = as_utc(self._clock.now())
                    order = Order.place(cart, now)
                    repo.save_new_order(session, order, request_key)
                    repo.append_event(
                        session, OrderPlaced(occurred_at=now, terms=order.terms)
                    )
                    repo.save_cart(session, cart.replace(()))
                    return order
                intent_id = new_id()
                session.add(
                    CheckoutIntentRow(
                        id=intent_id,
                        customer_id=customer_id,
                        payment_id=new_id(),
                        cart_revision=cart.revision,
                        request_key=request_key,
                        points=reserved_points,
                        lines=[repo.line_data(line) for line in cart.lines],
                        status="prepared",
                    )
                )
        # The intent and quote snapshot are committed before invoking Loyalty.
        return self.resume_checkout(intent_id)

    def _lock_intent(self, session: Session, intent_id: UUID) -> CheckoutIntentRow:
        row = session.scalars(
            update(CheckoutIntentRow)
            .where(CheckoutIntentRow.id == intent_id)
            .values(status=CheckoutIntentRow.status)
            .returning(CheckoutIntentRow)
        ).one_or_none()
        if row is None:
            raise OrderNotFound("Checkout intent not found")
        return row

    def _placed(self, session: Session, intent: CheckoutIntentRow) -> Order:
        row = session.get(OrderRow, intent.id)
        assert row is not None
        order = repo.load_order(row)
        self._expire(session, row, order, self._clock.now())
        return order

    def resume_checkout(self, intent_id: UUID) -> Order:
        loyalty = self._loyalty
        if loyalty is None:
            raise RuntimeError("Loyalty service is not configured")
        with transaction(self._factory) as session:
            intent = self._lock_intent(session, intent_id)
            if intent.status == "placed":
                return self._placed(session, intent)
            customer_id = intent.customer_id
            points = intent.points
            lines = tuple(repo.load_line(line) for line in intent.lines)
            subtotal = Money(sum(line.total.cents for line in lines))
            status = intent.status
        if status in {"aborted", "released"}:
            self.release_aborted_checkout(intent_id)
            raise InvariantViolation("Checkout aborted; reload cart and use a new key")
        try:
            quote = loyalty.reserve(customer_id, intent_id, points, subtotal)
            if (
                quote.order_id != intent_id
                or quote.reserved_points != points
                or quote.discount != Money(points)
            ):
                raise InvariantViolation("Loyalty reservation does not match intent")
        except (InvariantViolation, InvalidTransition) as exc:
            # A competing retry may already have placed the order. Never release
            # a reservation for a placed intent, even if a later reserve fails.
            with transaction(self._factory) as session:
                intent = self._lock_intent(session, intent_id)
                if intent.status == "placed":
                    return self._placed(session, intent)
                if intent.status == "prepared":
                    intent.status = "aborted"
                    cart = repo.lock_cart(session, customer_id)
                    if cart.revision == intent.cart_revision:
                        repo.save_cart(session, cart.replace(cart.lines))
            self.release_aborted_checkout(intent_id)
            raise InvariantViolation("Checkout points reservation rejected") from exc
        with transaction(self._factory) as session:
            intent = self._lock_intent(session, intent_id)
            if intent.status == "placed":
                return self._placed(session, intent)
            if intent.status != "prepared":
                raise InvariantViolation(
                    "Checkout aborted; reload cart and use a new key"
                )
            now = as_utc(self._clock.now())
            order = Order(
                OrderTerms(
                    intent.id,
                    intent.customer_id,
                    intent.payment_id,
                    intent.cart_revision,
                    lines,
                    now,
                    quote.discount,
                    points,
                )
            )
            repo.save_new_order(session, order, intent.request_key)
            repo.append_event(session, OrderPlaced(occurred_at=now, terms=order.terms))
            cart = repo.lock_cart(session, customer_id)
            if cart.revision == intent.cart_revision:
                repo.save_cart(session, cart.replace(()))
            intent.status = "placed"
            return order

    def release_aborted_checkout(self, intent_id: UUID) -> None:
        loyalty = self._loyalty
        if loyalty is None:
            raise RuntimeError("Loyalty service is not configured")
        with self._factory() as session:
            intent = session.get(CheckoutIntentRow, intent_id)
            if intent is None or intent.status != "aborted":
                return
            customer_id = intent.customer_id
        loyalty.release(customer_id, intent_id)
        with transaction(self._factory) as session:
            intent = self._lock_intent(session, intent_id)
            if intent.status == "aborted":
                intent.status = "released"

    def pending_checkouts(self) -> list[tuple[UUID, str]]:
        with self._factory() as session:
            rows = session.execute(
                select(CheckoutIntentRow.id, CheckoutIntentRow.status).where(
                    CheckoutIntentRow.status.in_(["prepared", "aborted"])
                )
            )
            return [(row.id, row.status) for row in rows]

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
            order.status in {OrderStatus.PAID, OrderStatus.FULFILLED},
        )

    def _lock_order(self, session: Session, order_id: UUID) -> OrderRow:
        row = session.scalars(
            update(OrderRow)
            .where(OrderRow.id == order_id)
            .values(status=OrderRow.status)
            .returning(OrderRow)
        ).one_or_none()
        if row is None:
            raise OrderNotFound("Order not found")
        return row

    def accept_payment_result(
        self, order_id: UUID, payment_id: UUID, amount: Money, *, succeeded: bool
    ) -> bool:
        """Return True only when a successful charge needs a compensating refund."""
        with transaction(self._factory) as session:
            row = self._lock_order(session, order_id)
            order = repo.load_order(row)
            if payment_id != order.terms.payment_id or amount != order.terms.payable:
                raise InvariantViolation("Payment result does not match order")
            now = as_utc(self._clock.now())
            self._expire(session, row, order, now)
            if succeeded:
                if order.status == OrderStatus.CANCELLED:
                    return True
                if order.accept_payment(payment_id, amount, now):
                    repo.save_state(row, order)
                    repo.append_event(
                        session, OrderPaid(occurred_at=now, terms=order.terms)
                    )
                return False
            if order.status in {OrderStatus.PAID, OrderStatus.FULFILLED}:
                raise InvalidTransition("Paid order received a contradictory failure")
            if order.cancel("payment_failed"):
                self._save_cancelled(session, row, order, now)
            return False

    def record_card_delivery(
        self, order_id: UUID, item_id: UUID, unit_index: int
    ) -> None:
        with transaction(self._factory) as session:
            row = self._lock_order(session, order_id)
            order = repo.load_order(row)
            if order.record_delivery(item_id, unit_index):
                repo.save_state(row, order)

    def record_delivery_expired(
        self, order_id: UUID, item_id: UUID, unit_index: int
    ) -> None:
        with transaction(self._factory) as session:
            row = self._lock_order(session, order_id)
            order = repo.load_order(row)
            order.record_expired_unit(item_id, unit_index)
            repo.save_state(row, order)

    def expire_pending_orders(self) -> None:
        # The first update obtains the SQLite writer lock before inspecting state.
        with transaction(self._factory) as session:
            rows = session.scalars(
                update(OrderRow)
                .where(OrderRow.status == OrderStatus.PENDING_PAYMENT.value)
                .values(status=OrderRow.status)
                .returning(OrderRow)
            ).all()
            now = self._clock.now()
            for row in rows:
                self._expire(session, row, repo.load_order(row), now)
