from dataclasses import FrozenInstanceError, dataclass
from datetime import UTC, datetime, timedelta, timezone

import pytest

from giftcard.shared.domain.clock import Clock, SystemClock, as_utc
from giftcard.shared.domain.errors import InvariantViolation
from giftcard.shared.domain.events import DomainEvent
from giftcard.shared.domain.identifiers import new_id


@dataclass(frozen=True, slots=True, kw_only=True)
class SampleEvent(DomainEvent):
    message: str


def test_aware_timestamps_are_normalized() -> None:
    local = datetime(2026, 12, 17, 12, tzinfo=timezone(timedelta(hours=2)))
    utc = as_utc(local)
    assert utc == datetime(2026, 12, 17, 10, tzinfo=UTC)
    assert utc.tzinfo is UTC


def test_naive_timestamps_are_rejected() -> None:
    with pytest.raises(InvariantViolation):
        as_utc(datetime(2026, 12, 17))
    with pytest.raises(InvariantViolation):
        DomainEvent(occurred_at=datetime(2026, 12, 17))


def test_system_clock_returns_aware_utc() -> None:
    clock: Clock = SystemClock()
    assert clock.now().tzinfo is UTC


def test_identifiers_are_unique_uuids() -> None:
    ids = {new_id() for _ in range(100)}
    assert len(ids) == 100
    assert all(value.version == 4 for value in ids)


def test_event_is_immutable_and_uses_stable_identity() -> None:
    instant = datetime(2026, 12, 17, tzinfo=UTC)
    event = SampleEvent(occurred_at=instant, message="created")
    other = SampleEvent(occurred_at=instant, message="created")
    restored = SampleEvent(
        occurred_at=instant, event_id=event.event_id, message="created"
    )
    assert event.event_id != other.event_id
    assert event == restored
    with pytest.raises(FrozenInstanceError):
        event.message = "updated"  # type: ignore[misc]
