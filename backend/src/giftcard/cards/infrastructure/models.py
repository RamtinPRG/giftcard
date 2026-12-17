"""Cards-owned storage and independent simulated delivery receipts."""

from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from giftcard.shared.infrastructure.database import Base


class CardRow(Base):
    __tablename__ = "cards_gift_cards"
    __table_args__ = (
        UniqueConstraint(
            "order_item_id", "unit_index", name="uq_cards_gift_cards_order_unit"
        ),
        CheckConstraint("unit_index >= 0 AND unit_index < 100", name="unit_index"),
        CheckConstraint("denomination_cents > 0", name="positive_denomination"),
        CheckConstraint(
            "status IN ('pending_issuance', 'issued', 'delivered', 'expired')",
            name="status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    order_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    customer_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    order_item_id: Mapped[UUID] = mapped_column(Uuid)
    unit_index: Mapped[int]
    product_id: Mapped[UUID] = mapped_column(Uuid)
    denomination_cents: Mapped[int]
    recipient: Mapped[str] = mapped_column(String(320))
    status: Mapped[str] = mapped_column(String(20))
    code: Mapped[str | None] = mapped_column(String(128), unique=True)
    issued_at: Mapped[str | None] = mapped_column(String(40))
    delivered_at: Mapped[str | None] = mapped_column(String(40))


class DeliveryRow(Base):
    __tablename__ = "cards_simulated_delivery"

    card_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    recipient: Mapped[str] = mapped_column(String(320))
    code_digest: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[str] = mapped_column(String(40))


class CardEventRow(Base):
    __tablename__ = "cards_outbox"

    event_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    aggregate_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    schema_version: Mapped[int]
    occurred_at: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict[str, object]] = mapped_column(JSON)
    published_at: Mapped[str | None] = mapped_column(String(40))
