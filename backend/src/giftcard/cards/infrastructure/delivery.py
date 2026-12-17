"""A durable fake email provider. No emails leave the application."""

from datetime import datetime
from hashlib import sha256
from uuid import UUID

from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session, sessionmaker

from giftcard.cards.infrastructure.models import DeliveryRow
from giftcard.shared.domain.clock import Clock, as_utc
from giftcard.shared.domain.errors import InvariantViolation
from giftcard.shared.infrastructure.database import transaction


class SimulatedEmailDelivery:
    def __init__(self, factory: sessionmaker[Session], clock: Clock) -> None:
        self._factory = factory
        self._clock = clock

    def deliver(
        self, card_id: UUID, recipient: str, code: str, expires_at: datetime
    ) -> bool:
        deadline = as_utc(expires_at).isoformat()
        digest = sha256(code.encode()).hexdigest()
        with transaction(self._factory) as session:
            if as_utc(self._clock.now()) >= as_utc(expires_at):
                return False
            session.execute(
                insert(DeliveryRow)
                .values(
                    card_id=card_id,
                    recipient=recipient,
                    code_digest=digest,
                    expires_at=deadline,
                )
                .on_conflict_do_nothing()
            )
            # Recheck after acquiring the writer lock; do not commit a new
            # simulated receipt if the deadline passed while waiting.
            if as_utc(self._clock.now()) >= as_utc(expires_at):
                session.rollback()
                return False
            row = session.get(DeliveryRow, card_id)
            assert row is not None
            if (row.recipient, row.code_digest, row.expires_at) != (
                recipient,
                digest,
                deadline,
            ):
                raise InvariantViolation("Conflicting delivery key")
            return True
