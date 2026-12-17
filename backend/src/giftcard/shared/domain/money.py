from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from giftcard.shared.domain.errors import InvariantViolation


@dataclass(frozen=True, slots=True)
class Money:
    """A nonnegative EUR amount, represented exactly in integer cents."""

    cents: int
    currency: Literal["EUR"] = "EUR"

    def __post_init__(self) -> None:
        if type(self.cents) is not int or self.cents < 0:
            raise InvariantViolation("Money requires nonnegative integer cents")
        if self.currency != "EUR":
            raise InvariantViolation("Only EUR is supported")

    def __add__(self, other: Money) -> Money:
        return Money(self.cents + other.cents)

    def __sub__(self, other: Money) -> Money:
        return Money(self.cents - other.cents)

    def __mul__(self, quantity: int) -> Money:
        if type(quantity) is not int or quantity < 0:
            raise InvariantViolation("Quantity must be a nonnegative integer")
        return Money(self.cents * quantity)
