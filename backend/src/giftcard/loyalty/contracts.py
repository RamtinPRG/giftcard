"""Public Loyalty integration contract; no persistence entities cross it."""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from giftcard.shared.domain.money import Money


@dataclass(frozen=True, slots=True)
class ReservationQuote:
    order_id: UUID
    reserved_points: int
    discount: Money


class LoyaltyCommands(Protocol):
    def reserve(
        self, customer_id: UUID, order_id: UUID, points: int, subtotal: Money
    ) -> ReservationQuote: ...

    def settle_paid(
        self, customer_id: UUID, order_id: UUID, reserved_points: int, payable: Money
    ) -> None: ...

    def release(self, customer_id: UUID, order_id: UUID) -> None: ...
