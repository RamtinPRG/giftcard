"""Read and acknowledge the contexts' common v1 event envelope."""

from dataclasses import dataclass
from typing import cast
from uuid import UUID

from sqlalchemy import Table, select, update
from sqlalchemy.orm import Session, sessionmaker

from giftcard.shared.domain.clock import Clock, as_utc
from giftcard.shared.infrastructure.database import transaction


@dataclass(frozen=True, slots=True)
class Envelope:
    event_id: UUID
    event_type: str
    schema_version: int
    payload: dict[str, object]


class Outbox:
    def __init__(
        self, factory: sessionmaker[Session], table: Table, clock: Clock
    ) -> None:
        self._factory = factory
        self._table = table
        self._clock = clock

    def pending(self) -> list[Envelope]:
        columns = self._table.c
        with self._factory() as session:
            rows = session.execute(
                select(
                    columns.event_id,
                    columns.event_type,
                    columns.schema_version,
                    columns.payload,
                )
                .where(columns.published_at.is_(None))
                .order_by(columns.occurred_at, columns.event_id)
            )
            return [
                Envelope(
                    cast(UUID, row.event_id),
                    cast(str, row.event_type),
                    cast(int, row.schema_version),
                    cast(dict[str, object], row.payload),
                )
                for row in rows
            ]

    def acknowledge(self, event_id: UUID) -> None:
        columns = self._table.c
        with transaction(self._factory) as session:
            session.execute(
                update(self._table)
                .where(columns.event_id == event_id, columns.published_at.is_(None))
                .values(published_at=as_utc(self._clock.now()).isoformat())
            )
