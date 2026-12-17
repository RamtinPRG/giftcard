"""Payment lifecycle, independent of persistence and external providers."""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from giftcard.shared.domain.errors import InvalidTransition, InvariantViolation
from giftcard.shared.domain.money import Money


class PaymentStatus(StrEnum):
    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REFUND_PENDING = "refund_pending"
    REFUNDED = "refunded"


class Outcome(StrEnum):
    UNKNOWN = "unknown"
    SUCCESS = "success"
    FAILURE = "failure"


@dataclass(frozen=True, slots=True)
class PaymentTerms:
    payment_id: UUID
    order_id: UUID
    customer_id: UUID
    amount: Money

    def __post_init__(self) -> None:
        if self.amount.cents == 0:
            raise InvariantViolation("Payment amount must be positive")


@dataclass(frozen=True, slots=True)
class GatewayResult:
    payment_id: UUID
    amount: Money
    outcome: Outcome
    reference: str | None = None


@dataclass(slots=True)
class Payment:
    terms: PaymentTerms
    status: PaymentStatus = PaymentStatus.PENDING
    reference: str | None = None

    def record_result(self, result: GatewayResult) -> bool:
        if (
            result.payment_id != self.terms.payment_id
            or result.amount != self.terms.amount
        ):
            raise InvariantViolation("Provider result does not match payment")
        if result.outcome == Outcome.UNKNOWN:
            return False
        if not result.reference or len(result.reference) > 128:
            raise InvariantViolation("Missing or invalid provider reference")
        target = (
            PaymentStatus.SUCCEEDED
            if result.outcome == Outcome.SUCCESS
            else PaymentStatus.FAILED
        )
        if self.status == PaymentStatus.PENDING:
            self.status = target
            self.reference = result.reference
            return True
        recorded = (
            PaymentStatus.SUCCEEDED
            if self.status in {PaymentStatus.REFUND_PENDING, PaymentStatus.REFUNDED}
            else self.status
        )
        if target != recorded or result.reference != self.reference:
            raise InvalidTransition("Contradictory provider result; reconcile manually")
        return False

    def request_refund(self) -> bool:
        if self.status in {PaymentStatus.REFUND_PENDING, PaymentStatus.REFUNDED}:
            return False
        if self.status != PaymentStatus.SUCCEEDED:
            raise InvalidTransition("Only a successful payment can be refunded")
        self.status = PaymentStatus.REFUND_PENDING
        return True

    def confirm_refund(self) -> bool:
        if self.status == PaymentStatus.REFUNDED:
            return False
        if self.status != PaymentStatus.REFUND_PENDING:
            raise InvalidTransition("Refund was not requested")
        self.status = PaymentStatus.REFUNDED
        return True
