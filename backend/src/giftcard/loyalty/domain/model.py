"""Pure LoyaltyAccount aggregate and per-order ledger."""

from dataclasses import dataclass, field, replace
from enum import StrEnum
from uuid import UUID

from giftcard.shared.domain.errors import InvalidTransition, InvariantViolation
from giftcard.shared.domain.money import Money

MAX_INTEGER = 2**63 - 1


class ReservationStatus(StrEnum):
    RESERVED = "reserved"
    CONSUMED = "consumed"
    RELEASED = "released"


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    order_id: UUID
    points: int
    subtotal: Money | None
    status: ReservationStatus
    earned: int = 0
    payable: Money | None = None


def discount_for(points: int, subtotal: Money) -> Money:
    if type(points) is not int or points < 0 or points % 100 != 0:
        raise InvariantViolation("Redeem whole blocks of 100 points")
    if not 0 < subtotal.cents <= MAX_INTEGER:
        raise InvariantViolation("Invalid subtotal")
    if points > subtotal.cents // 5:
        raise InvariantViolation("Discount exceeds 20% of subtotal")
    return Money(points)


@dataclass(slots=True)
class LoyaltyAccount:
    customer_id: UUID
    balance: int = 0
    entries: dict[UUID, LedgerEntry] = field(default_factory=dict)

    @property
    def reserved(self) -> int:
        return sum(
            entry.points
            for entry in self.entries.values()
            if entry.status == ReservationStatus.RESERVED
        )

    @property
    def available(self) -> int:
        return self.balance - self.reserved

    def reserve(self, order_id: UUID, points: int, subtotal: Money) -> None:
        discount_for(points, subtotal)
        existing = self.entries.get(order_id)
        if existing is not None:
            if existing.status != ReservationStatus.RESERVED:
                raise InvalidTransition("Order loyalty outcome already finalized")
            if existing.points != points or existing.subtotal != subtotal:
                raise InvariantViolation("Conflicting points reservation")
            return
        if points == 0:
            return
        if points > self.available:
            raise InvariantViolation("Insufficient available points")
        self.entries[order_id] = LedgerEntry(
            order_id, points, subtotal, ReservationStatus.RESERVED
        )

    def settle_paid(self, order_id: UUID, reserved_points: int, payable: Money) -> None:
        if (
            type(reserved_points) is not int
            or reserved_points < 0
            or reserved_points % 100 != 0
            or not 0 < payable.cents <= MAX_INTEGER
        ):
            raise InvariantViolation("Invalid paid order terms")
        entry = self.entries.get(order_id)
        if entry is not None:
            if entry.status == ReservationStatus.RELEASED:
                raise InvalidTransition("Released order cannot earn points")
            if entry.points != reserved_points:
                raise InvariantViolation("Paid order does not match reservation")
            if entry.status == ReservationStatus.CONSUMED:
                if entry.payable != payable:
                    raise InvariantViolation("Conflicting paid order outcome")
                return
            if entry.subtotal != payable + Money(reserved_points):
                raise InvariantViolation("Paid amount does not match reservation")
        elif reserved_points:
            raise InvariantViolation("Paid order is missing its reservation")
        else:
            entry = LedgerEntry(order_id, 0, payable, ReservationStatus.RESERVED)
        earned = payable.cents // 100
        balance = self.balance - reserved_points + earned
        if not 0 <= balance <= MAX_INTEGER or reserved_points > self.balance:
            raise InvariantViolation("Invalid resulting points balance")
        self.balance = balance
        self.entries[order_id] = replace(
            entry, status=ReservationStatus.CONSUMED, earned=earned, payable=payable
        )

    def release(self, order_id: UUID) -> None:
        entry = self.entries.get(order_id)
        if entry is None:
            # Durable cancellation tombstone prevents late/reordered paid events.
            self.entries[order_id] = LedgerEntry(
                order_id, 0, None, ReservationStatus.RELEASED
            )
        elif entry.status == ReservationStatus.CONSUMED:
            raise InvalidTransition("Paid order cannot release points")
        elif entry.status == ReservationStatus.RESERVED:
            self.entries[order_id] = replace(entry, status=ReservationStatus.RELEASED)
