from uuid import uuid4

import pytest

from giftcard.loyalty.domain.model import (
    LoyaltyAccount,
    ReservationStatus,
    discount_for,
)
from giftcard.shared.domain.errors import InvalidTransition, InvariantViolation
from giftcard.shared.domain.money import Money


def test_earn_floor_and_duplicate_paid() -> None:
    account = LoyaltyAccount(uuid4())
    order = uuid4()
    account.settle_paid(order, 0, Money(10099))
    account.settle_paid(order, 0, Money(10099))
    assert account.balance == 100
    assert account.entries[order].earned == 100
    with pytest.raises(InvariantViolation):
        account.settle_paid(order, 0, Money(10100))


def test_reserve_and_settle_atomically() -> None:
    account = LoyaltyAccount(uuid4())
    account.settle_paid(uuid4(), 0, Money(50000))
    order = uuid4()
    account.reserve(order, 200, Money(1000))
    account.reserve(order, 200, Money(1000))
    assert (account.balance, account.reserved, account.available) == (500, 200, 300)
    with pytest.raises(InvariantViolation):
        account.settle_paid(order, 200, Money(801))
    assert account.available == 300
    account.settle_paid(order, 200, Money(800))
    account.settle_paid(order, 200, Money(800))
    assert (account.balance, account.reserved, account.available) == (308, 0, 308)
    assert account.entries[order].status == ReservationStatus.CONSUMED
    with pytest.raises(InvalidTransition):
        account.release(order)


@pytest.mark.parametrize("points", [-100, 1, 150, 300, True])
def test_invalid_discount(points: int) -> None:
    with pytest.raises(InvariantViolation):
        discount_for(points, Money(1000))


def test_exact_discount_boundary() -> None:
    assert discount_for(200, Money(1000)) == Money(200)
    with pytest.raises(InvariantViolation):
        discount_for(200, Money(999))


def test_release_once_and_no_reopening() -> None:
    account = LoyaltyAccount(uuid4())
    account.settle_paid(uuid4(), 0, Money(30000))
    order = uuid4()
    account.reserve(order, 200, Money(1000))
    account.release(order)
    account.release(order)
    assert account.available == account.balance == 300
    with pytest.raises(InvalidTransition):
        account.reserve(order, 200, Money(1000))
    with pytest.raises(InvalidTransition):
        account.settle_paid(order, 200, Money(800))


def test_zero_reservation_and_cancelled_tombstone() -> None:
    account = LoyaltyAccount(uuid4())
    order = uuid4()
    account.reserve(order, 0, Money(1000))
    assert not account.entries
    account.release(order)
    with pytest.raises(InvalidTransition):
        account.settle_paid(order, 0, Money(1000))
    with pytest.raises(InvariantViolation):
        account.settle_paid(uuid4(), 100, Money(900))


def test_insufficient_points_and_conflicting_replay() -> None:
    account = LoyaltyAccount(uuid4())
    account.settle_paid(uuid4(), 0, Money(20000))
    order = uuid4()
    account.reserve(order, 100, Money(1000))
    with pytest.raises(InvariantViolation):
        account.reserve(order, 100, Money(2000))
    with pytest.raises(InvariantViolation):
        account.reserve(uuid4(), 200, Money(1000))
    assert account.available == 100
