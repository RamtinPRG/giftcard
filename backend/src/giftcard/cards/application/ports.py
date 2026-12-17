"""Delivery provider contract; card ID is the stable idempotency key."""

from datetime import datetime
from typing import Protocol
from uuid import UUID


class EmailDelivery(Protocol):
    def deliver(
        self, card_id: UUID, recipient: str, code: str, expires_at: datetime
    ) -> bool: ...
