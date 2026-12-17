"""Ordering owns these tables; JSON stores aggregate-local immutable snapshots."""

from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from giftcard.shared.infrastructure.database import Base


class CartRow(Base):
    __tablename__ = "ordering_carts"
    __table_args__ = (CheckConstraint("revision >= 0", name="revision"),)

    customer_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    revision: Mapped[int]
    lines: Mapped[list[dict[str, object]]] = mapped_column(JSON)


class OrderRow(Base):
    __tablename__ = "ordering_orders"
    __table_args__ = (
        UniqueConstraint("customer_id", "cart_revision"),
        UniqueConstraint(
            "customer_id", "request_key", name="uq_ordering_orders_customer_request"
        ),
        CheckConstraint("cart_revision >= 0", name="cart_revision"),
        CheckConstraint("discount_cents >= 0", name="discount"),
        CheckConstraint("reserved_points >= 0", name="points"),
        CheckConstraint(
            "status IN ('pending_payment', 'paid', 'cancelled', 'fulfilled')",
            name="status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    customer_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    payment_id: Mapped[UUID] = mapped_column(Uuid, unique=True)
    cart_revision: Mapped[int]
    request_key: Mapped[str] = mapped_column(String(128))
    placed_at: Mapped[str] = mapped_column(String(40))
    lines: Mapped[list[dict[str, object]]] = mapped_column(JSON)
    discount_cents: Mapped[int]
    reserved_points: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))
    cancellation_reason: Mapped[str | None] = mapped_column(String(40))
    delivered: Mapped[list[list[str | int]]] = mapped_column(JSON)
    fulfillment_error: Mapped[str | None] = mapped_column(String(80))


class OrderingEventRow(Base):
    __tablename__ = "ordering_outbox"

    event_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    aggregate_id: Mapped[UUID] = mapped_column(Uuid, index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    schema_version: Mapped[int]
    occurred_at: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict[str, object]] = mapped_column(JSON)
    published_at: Mapped[str | None] = mapped_column(String(40))


class CheckoutIntentRow(Base):
    """Durable claim on a cart revision before an independent reservation."""

    __tablename__ = "ordering_checkout_intents"
    __table_args__ = (
        UniqueConstraint("customer_id", "cart_revision"),
        UniqueConstraint(
            "customer_id", "request_key", name="uq_ordering_checkout_intents_request"
        ),
        CheckConstraint("points > 0 AND points % 100 = 0", name="points"),
        CheckConstraint(
            "status IN ('prepared', 'placed', 'aborted', 'released')", name="status"
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    customer_id: Mapped[UUID] = mapped_column(Uuid)
    payment_id: Mapped[UUID] = mapped_column(Uuid, unique=True)
    cart_revision: Mapped[int]
    request_key: Mapped[str] = mapped_column(String(128))
    points: Mapped[int]
    lines: Mapped[list[dict[str, object]]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16))
