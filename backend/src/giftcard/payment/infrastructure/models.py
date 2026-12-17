"""Payment-owned tables, including the independent simulated provider state."""

from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from giftcard.shared.infrastructure.database import Base


class PaymentRow(Base):
    __tablename__ = "payment_attempts"
    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="positive_amount"),
        CheckConstraint(
            "status IN ('pending', 'succeeded', 'failed', "
            "'refund_pending', 'refunded')",
            name="status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    order_id: Mapped[UUID] = mapped_column(Uuid, unique=True)
    customer_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    amount_cents: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))
    reference: Mapped[str | None] = mapped_column(String(128))


class ProviderRow(Base):
    __tablename__ = "payment_simulated_provider"
    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="positive_amount"),
        CheckConstraint("outcome IN ('unknown', 'success', 'failure')", name="outcome"),
        CheckConstraint("refunded IN (0, 1)", name="refunded_boolean"),
    )

    payment_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    amount_cents: Mapped[int]
    outcome: Mapped[str] = mapped_column(String(12))
    refunded: Mapped[bool]


class PaymentEventRow(Base):
    __tablename__ = "payment_outbox"

    event_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    aggregate_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    schema_version: Mapped[int]
    occurred_at: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict[str, object]] = mapped_column(JSON)
    published_at: Mapped[str | None] = mapped_column(String(40))
