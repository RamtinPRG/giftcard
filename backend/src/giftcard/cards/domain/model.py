"""Gift card lifecycle independent of persistence and delivery providers."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from giftcard.shared.domain.clock import as_utc
from giftcard.shared.domain.errors import InvalidTransition, InvariantViolation
from giftcard.shared.domain.money import Money

VALIDITY = timedelta(days=365)


class CardStatus(StrEnum):
    PENDING_ISSUANCE = "pending_issuance"
    ISSUED = "issued"
    DELIVERED = "delivered"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class CardTerms:
    order_id: UUID
    customer_id: UUID
    order_item_id: UUID
    unit_index: int
    product_id: UUID
    denomination: Money
    recipient: str

    def __post_init__(self) -> None:
        if type(self.unit_index) is not int or not 0 <= self.unit_index < 100:
            raise InvariantViolation("Invalid order unit index")
        if self.denomination.cents <= 0:
            raise InvariantViolation("Card denomination must be positive")
        if (
            len(self.recipient) > 320
            or self.recipient.count("@") != 1
            or any(c.isspace() for c in self.recipient)
            or not all(self.recipient.split("@"))
        ):
            raise InvariantViolation("Invalid recipient address")


@dataclass(slots=True)
class GiftCard:
    card_id: UUID
    terms: CardTerms
    status: CardStatus = CardStatus.PENDING_ISSUANCE
    code: str | None = None
    issued_at: datetime | None = None
    delivered_at: datetime | None = None

    @property
    def expires_at(self) -> datetime | None:
        return None if self.issued_at is None else self.issued_at + VALIDITY

    def issue(self, code: str, now: datetime) -> bool:
        if self.status != CardStatus.PENDING_ISSUANCE:
            return False
        if not code or len(code) > 128:
            raise InvariantViolation("Invalid simulated card code")
        self.issued_at = as_utc(now)
        self.code = code
        self.status = CardStatus.ISSUED
        return True

    def expire(self, now: datetime) -> bool:
        deadline = self.expires_at
        if (
            self.status in {CardStatus.ISSUED, CardStatus.DELIVERED}
            and deadline is not None
            and as_utc(now) >= deadline
        ):
            self.status = CardStatus.EXPIRED
            return True
        return False

    def confirm_delivery(self, now: datetime) -> bool:
        now = as_utc(now)
        if self.status == CardStatus.DELIVERED:
            return False
        if self.status != CardStatus.ISSUED:
            raise InvalidTransition("Only issued cards can be delivered")
        deadline = self.expires_at
        assert deadline is not None and self.issued_at is not None
        if now < self.issued_at or now >= deadline:
            raise InvalidTransition("Delivery is outside card validity")
        self.delivered_at = now
        self.status = CardStatus.DELIVERED
        return True
