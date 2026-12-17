from datetime import UTC, datetime
from typing import Protocol

from giftcard.shared.domain.errors import InvariantViolation


def as_utc(value: datetime) -> datetime:
    """Normalize an aware timestamp; never guess the timezone of a naive one."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise InvariantViolation("A timezone-aware timestamp is required")
    return value.astimezone(UTC)


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)
