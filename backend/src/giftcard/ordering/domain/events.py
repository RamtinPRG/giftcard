"""Domain facts owned by Ordering; serialized by infrastructure."""

from dataclasses import dataclass

from giftcard.ordering.domain.model import OrderTerms
from giftcard.shared.domain.events import DomainEvent


@dataclass(frozen=True, slots=True, kw_only=True)
class OrderPlaced(DomainEvent):
    terms: OrderTerms


@dataclass(frozen=True, slots=True, kw_only=True)
class OrderCancelled(DomainEvent):
    terms: OrderTerms
    reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class OrderPaid(DomainEvent):
    terms: OrderTerms
