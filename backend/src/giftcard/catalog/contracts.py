"""Public Catalog read contracts; consumers never receive ORM objects."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

from giftcard.shared.domain.errors import DomainError


class ProductNotFound(DomainError):
    """The requested product does not exist."""


@dataclass(frozen=True, slots=True)
class PriceQuote:
    product_id: UUID
    price_cents: int
    denomination_cents: int
    active: bool
    version: int
    currency: Literal["EUR"] = "EUR"


class PriceQuoteReader(Protocol):
    def get_price_quotes(
        self, product_ids: Sequence[UUID]
    ) -> dict[UUID, PriceQuote]: ...
