"""Simple persistence-facing Catalog model and transactional use cases."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import case, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from giftcard.catalog.contracts import PriceQuote, ProductNotFound
from giftcard.catalog.models import ProductRow
from giftcard.shared.domain.errors import DomainError, InvariantViolation
from giftcard.shared.domain.identifiers import new_id
from giftcard.shared.domain.money import Money
from giftcard.shared.infrastructure.database import transaction

# SQLite INTEGER is signed 64-bit. Keep individual offers comfortably below it.
MAX_AMOUNT_CENTS = 1_000_000_000


class StaleProductVersion(DomainError):
    """The caller must reload the product before attempting another update."""


@dataclass(frozen=True, slots=True)
class ProductData:
    name: str
    price_cents: int
    denomination_cents: int
    active: bool = True

    def __post_init__(self) -> None:
        name = self.name.strip()
        if not 1 <= len(name) <= 120:
            raise InvariantViolation("Product name must contain 1–120 characters")
        object.__setattr__(self, "name", name)
        for amount in (self.price_cents, self.denomination_cents):
            if not 0 < Money(amount).cents <= MAX_AMOUNT_CENTS:
                raise InvariantViolation("Product amount is outside the allowed range")
        if type(self.active) is not bool:
            raise InvariantViolation("Product active status must be a boolean")


@dataclass(frozen=True, slots=True)
class ProductView:
    product_id: UUID
    name: str
    price_cents: int
    denomination_cents: int
    active: bool
    version: int
    currency: str = "EUR"


def _view(row: ProductRow) -> ProductView:
    return ProductView(
        product_id=row.id,
        name=row.name,
        price_cents=row.price_cents,
        denomination_cents=row.denomination_cents,
        active=row.active,
        version=row.version,
    )


def _quote(row: ProductRow) -> PriceQuote:
    return PriceQuote(
        product_id=row.id,
        price_cents=row.price_cents,
        denomination_cents=row.denomination_cents,
        active=row.active,
        version=row.version,
    )


class CatalogService:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory

    def create_product(self, data: ProductData) -> ProductView:
        with transaction(self._factory) as session:
            row = ProductRow(
                id=new_id(),
                name=data.name,
                price_cents=data.price_cents,
                denomination_cents=data.denomination_cents,
                active=data.active,
                version=1,
            )
            session.add(row)
            session.flush()
            return _view(row)

    def list_products(self, *, include_inactive: bool = False) -> list[ProductView]:
        statement = select(ProductRow).order_by(ProductRow.name, ProductRow.id)
        if not include_inactive:
            statement = statement.where(ProductRow.active.is_(True))
        with self._factory() as session:
            return [_view(row) for row in session.scalars(statement)]

    def get_product(
        self, product_id: UUID, *, include_inactive: bool = False
    ) -> ProductView:
        with self._factory() as session:
            row = session.get(ProductRow, product_id)
            if row is None or (not row.active and not include_inactive):
                raise ProductNotFound("Product not found")
            return _view(row)

    def update_product(
        self, product_id: UUID, data: ProductData, *, expected_version: int
    ) -> ProductView:
        if type(expected_version) is not int or not 1 <= expected_version <= 2**63 - 1:
            raise InvariantViolation("Expected version must be a positive integer")
        changed = or_(
            ProductRow.name != data.name,
            ProductRow.price_cents != data.price_cents,
            ProductRow.denomination_cents != data.denomination_cents,
            ProductRow.active != data.active,
        )
        # Compare-and-swap is the first DB statement in this transaction. Avoid
        # a read-to-write transaction upgrade, which can fail under SQLite WAL.
        statement = (
            update(ProductRow)
            .where(ProductRow.id == product_id, ProductRow.version == expected_version)
            .values(
                name=data.name,
                price_cents=data.price_cents,
                denomination_cents=data.denomination_cents,
                active=data.active,
                version=case(
                    (changed, ProductRow.version + 1), else_=ProductRow.version
                ),
            )
            .returning(ProductRow)
        )
        with transaction(self._factory) as session:
            row = session.scalars(statement).one_or_none()
            if row is not None:
                return _view(row)
            if session.get(ProductRow, product_id) is None:
                raise ProductNotFound("Product not found")
            raise StaleProductVersion("Product version changed; reload and retry")

    def get_price_quotes(self, product_ids: Sequence[UUID]) -> dict[UUID, PriceQuote]:
        """Return a consistent batch snapshot, including inactive offers."""
        ids = set(product_ids)
        if not ids:
            return {}
        with self._factory() as session:
            rows = session.scalars(select(ProductRow).where(ProductRow.id.in_(ids)))
            quotes = {row.id: _quote(row) for row in rows}
            if quotes.keys() != ids:
                raise ProductNotFound("One or more products not found")
            return quotes

    def get_price_quote(self, product_id: UUID) -> PriceQuote:
        return self.get_price_quotes([product_id])[product_id]
