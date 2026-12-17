"""Public Ordering contract for payment initiation."""

from dataclasses import dataclass
from uuid import UUID

from giftcard.shared.domain.money import Money


@dataclass(frozen=True, slots=True)
class PaymentRequest:
    order_id: UUID
    payment_id: UUID
    customer_id: UUID
    amount: Money
    payable: bool
    accepted: bool = False
