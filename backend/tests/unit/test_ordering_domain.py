from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from giftcard.ordering.domain.model import Cart, Line, Order, OrderStatus
from giftcard.shared.domain.errors import InvalidTransition, InvariantViolation
from giftcard.shared.domain.money import Money

NOW = datetime(2026, 12, 17, tzinfo=UTC)


def line(quantity: int = 2) -> Line:
    return Line(
        uuid4(), uuid4(), 1, Money(4900), Money(5000), quantity, "buyer@example.com"
    )


def order() -> Order:
    return Order.place(Cart(uuid4()).replace((line(),)), NOW)


def test_immutable_order_snapshot_and_cart_revision() -> None:
    cart = Cart(uuid4()).replace((line(),))
    placed = Order.place(cart, NOW)
    next_cart = cart.replace(())
    assert next_cart.revision == 2 and next_cart.lines == ()
    assert placed.terms.payable == Money(9800)
    assert placed.terms.lines == cart.lines
    assert placed.terms.expires_at == NOW + timedelta(minutes=15)
    with pytest.raises(FrozenInstanceError):
        placed.terms.lines = ()


@pytest.mark.parametrize("quantity", [0, -1, 101, True])
def test_invalid_quantity(quantity: int) -> None:
    with pytest.raises(InvariantViolation):
        line(quantity)


def test_empty_order_rejected() -> None:
    with pytest.raises(InvariantViolation):
        Order.place(Cart(uuid4()), NOW)


def test_invalid_discount_rejected() -> None:
    with pytest.raises(InvariantViolation):
        replace(order().terms, discount=Money(2000), reserved_points=2000)


def test_deadline_and_payment_identity() -> None:
    placed = order()
    with pytest.raises(InvariantViolation):
        placed.accept_payment(uuid4(), placed.terms.payable, NOW)
    with pytest.raises(InvariantViolation):
        placed.accept_payment(placed.terms.payment_id, Money(1), NOW)
    with pytest.raises(InvalidTransition):
        placed.accept_payment(
            placed.terms.payment_id, placed.terms.payable, placed.terms.expires_at
        )
    assert placed.expire(placed.terms.expires_at)
    assert placed.status is OrderStatus.CANCELLED
    assert not placed.expire(placed.terms.expires_at)
    with pytest.raises(InvalidTransition):
        placed.accept_payment(placed.terms.payment_id, placed.terms.payable, NOW)


def test_delivery_deduplicates_and_fulfills_only_all_units() -> None:
    placed = order()
    item = placed.terms.lines[0].item_id
    with pytest.raises(InvalidTransition):
        placed.record_delivery(item, 0)
    assert placed.accept_payment(placed.terms.payment_id, placed.terms.payable, NOW)
    assert not placed.accept_payment(placed.terms.payment_id, placed.terms.payable, NOW)
    with pytest.raises(InvalidTransition):
        placed.cancel("customer_cancelled")
    with pytest.raises(InvariantViolation):
        placed.record_delivery(item, 2)
    assert placed.record_delivery(item, 0)
    assert not placed.record_delivery(item, 0)
    assert placed.status is OrderStatus.PAID
    assert placed.record_delivery(item, 1)
    assert placed.status is OrderStatus.FULFILLED
    assert not placed.record_delivery(item, 1)
