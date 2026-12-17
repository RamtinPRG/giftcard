from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from giftcard.shared.domain.clock import as_utc
from giftcard.shared.domain.identifiers import new_id


@dataclass(frozen=True, slots=True, kw_only=True)
class DomainEvent:
    """Base for immutable facts; context-specific subclasses own the payload."""

    occurred_at: datetime
    event_id: UUID = field(default_factory=new_id)

    def __post_init__(self) -> None:
        object.__setattr__(self, "occurred_at", as_utc(self.occurred_at))
