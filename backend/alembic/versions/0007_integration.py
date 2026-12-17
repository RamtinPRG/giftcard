"""Persist checkout intents and visible fulfillment exceptions."""

import sqlalchemy as sa
from alembic import op

revision = "0007_integration"
down_revision = "0006_loyalty"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "ordering_orders", sa.Column("fulfillment_error", sa.String(80), nullable=True)
    )
    op.create_table(
        "ordering_checkout_intents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("cart_revision", sa.Integer(), nullable=False),
        sa.Column("request_key", sa.String(128), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("lines", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.CheckConstraint(
            "points > 0 AND points % 100 = 0",
            name=op.f("ck_ordering_checkout_intents_points"),
        ),
        sa.CheckConstraint(
            "status IN ('prepared', 'placed', 'aborted', 'released')",
            name=op.f("ck_ordering_checkout_intents_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ordering_checkout_intents")),
        sa.UniqueConstraint(
            "customer_id",
            "cart_revision",
            name=op.f("uq_ordering_checkout_intents_customer_id"),
        ),
        sa.UniqueConstraint(
            "customer_id",
            "request_key",
            name=op.f("uq_ordering_checkout_intents_request"),
        ),
        sa.UniqueConstraint(
            "payment_id", name=op.f("uq_ordering_checkout_intents_payment_id")
        ),
    )


def downgrade() -> None:
    op.drop_table("ordering_checkout_intents")
    with op.batch_alter_table("ordering_orders") as batch:
        batch.drop_column("fulfillment_error")
