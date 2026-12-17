from dataclasses import FrozenInstanceError

import pytest

from giftcard.shared.domain.errors import InvariantViolation
from giftcard.shared.domain.money import Money


def test_money_is_immutable_and_compares_by_value() -> None:
    amount = Money(150)
    assert amount == Money(150)
    assert amount != Money(151)
    assert hash(amount) == hash(Money(150))
    with pytest.raises(FrozenInstanceError):
        amount.cents = 1  # type: ignore[misc]


@pytest.mark.parametrize("value", [-1, 1.5, True, "100"])
def test_money_rejects_invalid_cents(value: object) -> None:
    with pytest.raises(InvariantViolation):
        Money(value)  # type: ignore[arg-type]


def test_only_eur_is_supported() -> None:
    with pytest.raises(InvariantViolation):
        Money(100, "USD")  # type: ignore[arg-type]


def test_arithmetic_uses_exact_cents() -> None:
    assert Money(100) + Money(25) == Money(125)
    assert Money(125) - Money(25) == Money(100)
    assert Money(125) * 3 == Money(375)
    assert Money(125) * 0 == Money(0)
    assert Money(125) - Money(125) == Money(0)


def test_subtraction_cannot_produce_negative_money() -> None:
    with pytest.raises(InvariantViolation):
        Money(100) - Money(101)


@pytest.mark.parametrize("quantity", [-1, 1.5, True])
def test_multiplication_rejects_invalid_quantities(quantity: object) -> None:
    with pytest.raises(InvariantViolation):
        Money(100) * quantity  # type: ignore[operator]
