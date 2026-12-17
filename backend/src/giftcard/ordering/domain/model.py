"""Pure Ordering aggregate behavior; no ORM or HTTP imports."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from giftcard.shared.domain.clock import as_utc
from giftcard.shared.domain.errors import InvalidTransition, InvariantViolation
from giftcard.shared.domain.identifiers import new_id
from giftcard.shared.domain.money import Money

MAX_LINES = 100
MAX_QUANTITY = 100
PAYMENT_WINDOW = timedelta(minutes=15)


@dataclass(frozen=True, slots=True)
class Line:
    """An accepted product snapshot, not a reference to a mutable price."""

    item_id: UUID
    product_id: UUID
    version: int
    unit_price: Money
    denomination: Money
    quantity: int
    recipient: str

    def __post_init__(self) -> None:
        if type(self.quantity) is not int or not 1 <= self.quantity <= MAX_QUANTITY:
            raise InvariantViolation("Quantity must be between 1 and 100")
        if type(self.version) is not int or self.version < 1:
            raise InvariantViolation("Invalid product version")
        if not self.unit_price.cents or not self.denomination.cents:
            raise InvariantViolation("Product amounts must be positive")
        if (
            len(self.recipient) > 320
            or self.recipient.count("@") != 1
            or any(c.isspace() for c in self.recipient)
            or not all(self.recipient.rsplit("@", 1))
        ):
            raise InvariantViolation("Invalid recipient address")

    @property
    def total(self) -> Money:
        return self.unit_price * self.quantity


def _validate_lines(lines: tuple[Line, ...]) -> None:
    if len(lines) > MAX_LINES or len({line.item_id for line in lines}) != len(lines):
        raise InvariantViolation("Invalid or duplicate cart lines")


@dataclass(frozen=True, slots=True)
class Cart:
    customer_id: UUID
    revision: int = 0
    lines: tuple[Line, ...] = ()

    def __post_init__(self) -> None:
        _validate_lines(self.lines)
        if self.revision < 0:
            raise InvariantViolation("Invalid cart revision")

    def replace(self, lines: tuple[Line, ...]) -> Cart:
        return Cart(self.customer_id, self.revision + 1, lines)

    @property
    def subtotal(self) -> Money:
        return Money(sum(line.total.cents for line in self.lines))


class OrderStatus(StrEnum):
    PENDING_PAYMENT = "pending_payment"
    PAID = "paid"
    CANCELLED = "cancelled"
    FULFILLED = "fulfilled"


@dataclass(frozen=True, slots=True)
class OrderTerms:
    """Immutable commercial terms owned by an Order."""

    order_id: UUID
    customer_id: UUID
    payment_id: UUID
    cart_revision: int
    lines: tuple[Line, ...]
    placed_at: datetime
    discount: Money = Money(0)
    reserved_points: int = 0

    def __post_init__(self) -> None:
        _validate_lines(self.lines)
        if not self.lines:
            raise InvariantViolation("Cannot place an empty order")
        if self.cart_revision < 0:
            raise InvariantViolation("Invalid cart revision")
        if (
            type(self.reserved_points) is not int
            or self.reserved_points < 0
            or self.reserved_points % 100 != 0
            or self.discount.cents != self.reserved_points
            or self.discount.cents > self.subtotal.cents // 5
        ):
            raise InvariantViolation("Invalid order discount")
        object.__setattr__(self, "placed_at", as_utc(self.placed_at))

    @property
    def subtotal(self) -> Money:
        return Money(sum(line.total.cents for line in self.lines))

    @property
    def payable(self) -> Money:
        return self.subtotal - self.discount

    @property
    def expires_at(self) -> datetime:
        return self.placed_at + PAYMENT_WINDOW


@dataclass(slots=True)
class Order:
    terms: OrderTerms
    status: OrderStatus = OrderStatus.PENDING_PAYMENT
    cancellation_reason: str | None = None
    delivered: set[tuple[UUID, int]] = field(default_factory=set)
    fulfillment_error: str | None = None

    @classmethod
    def place(cls, cart: Cart, now: datetime) -> Order:
        return cls(
            OrderTerms(
                new_id(), cart.customer_id, new_id(), cart.revision, cart.lines, now
            )
        )

    def accept_payment(self, payment_id: UUID, amount: Money, now: datetime) -> bool:
        if payment_id != self.terms.payment_id or amount != self.terms.payable:
            raise InvariantViolation("Payment does not match order")
        if self.status in {OrderStatus.PAID, OrderStatus.FULFILLED}:
            return False
        if self.status != OrderStatus.PENDING_PAYMENT:
            raise InvalidTransition("Cancelled order cannot accept payment")
        if as_utc(now) >= self.terms.expires_at:
            raise InvalidTransition("Payment deadline reached")
        self.status = OrderStatus.PAID
        return True

    def cancel(self, reason: str) -> bool:
        if self.status == OrderStatus.CANCELLED:
            return False
        if self.status != OrderStatus.PENDING_PAYMENT:
            raise InvalidTransition("Only pending orders can be cancelled")
        self.status = OrderStatus.CANCELLED
        self.cancellation_reason = reason
        return True

    def expire(self, now: datetime) -> bool:
        if (
            self.status == OrderStatus.PENDING_PAYMENT
            and as_utc(now) >= self.terms.expires_at
        ):
            return self.cancel("expired")
        return False

    def record_delivery(self, item_id: UUID, unit_index: int) -> bool:
        if self.status not in {OrderStatus.PAID, OrderStatus.FULFILLED}:
            raise InvalidTransition("Only paid orders can record deliveries")
        quantity = next(
            (line.quantity for line in self.terms.lines if line.item_id == item_id), 0
        )
        if type(unit_index) is not int or not 0 <= unit_index < quantity:
            raise InvariantViolation("Unknown order unit")
        key = (item_id, unit_index)
        if key in self.delivered:
            return False
        self.delivered.add(key)
        if len(self.delivered) == sum(line.quantity for line in self.terms.lines):
            self.status = OrderStatus.FULFILLED
        return True

    def record_expired_unit(self, item_id: UUID, unit_index: int) -> None:
        if self.status not in {OrderStatus.PAID, OrderStatus.FULFILLED}:
            raise InvalidTransition("Only paid orders can record fulfillment issues")
        quantity = next(
            (line.quantity for line in self.terms.lines if line.item_id == item_id), 0
        )
        if type(unit_index) is not int or not 0 <= unit_index < quantity:
            raise InvariantViolation("Unknown order unit")
        if (item_id, unit_index) not in self.delivered:
            self.fulfillment_error = "gift_card_expired_before_delivery"
