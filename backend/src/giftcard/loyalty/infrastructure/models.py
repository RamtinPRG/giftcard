"""Loyalty-owned account balance and durable per-order outcome ledger."""

from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from giftcard.shared.infrastructure.database import Base


class AccountRow(Base):
    __tablename__ = "loyalty_accounts"
    __table_args__ = (CheckConstraint("balance >= 0", name="balance"),)

    customer_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    balance: Mapped[int]


class LedgerRow(Base):
    __tablename__ = "loyalty_ledger"
    __table_args__ = (
        CheckConstraint("points >= 0 AND points % 100 = 0", name="points"),
        CheckConstraint("earned >= 0", name="earned"),
        CheckConstraint("subtotal_cents > 0", name="subtotal"),
        CheckConstraint("payable_cents > 0", name="payable"),
        CheckConstraint(
            "status IN ('reserved', 'consumed', 'released')", name="status"
        ),
    )

    order_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    customer_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("loyalty_accounts.customer_id"), index=True
    )
    points: Mapped[int]
    subtotal_cents: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(12))
    earned: Mapped[int]
    payable_cents: Mapped[int | None]
    updated_at: Mapped[str] = mapped_column(String(40))
