"""Catalog-owned persistence model."""

from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from giftcard.shared.infrastructure.database import Base


class ProductRow(Base):
    __tablename__ = "catalog_products"
    __table_args__ = (
        CheckConstraint("price_cents > 0", name="positive_price"),
        CheckConstraint("denomination_cents > 0", name="positive_denomination"),
        CheckConstraint("version > 0", name="positive_version"),
        CheckConstraint("active IN (0, 1)", name="active_boolean"),
        CheckConstraint("length(trim(name)) BETWEEN 1 AND 120", name="name_length"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    price_cents: Mapped[int] = mapped_column(Integer)
    denomination_cents: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean)
    version: Mapped[int] = mapped_column(Integer)
