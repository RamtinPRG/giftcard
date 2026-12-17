"""Add independent Payment attempts, simulated provider, and outbox."""

import sqlalchemy as sa
from alembic import op

revision = "0004_payment"
down_revision = "0003_ordering"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payment_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("reference", sa.String(128), nullable=True),
        sa.CheckConstraint(
            "amount_cents > 0", name=op.f("ck_payment_attempts_positive_amount")
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'succeeded', 'failed', "
            "'refund_pending', 'refunded')",
            name=op.f("ck_payment_attempts_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payment_attempts")),
        sa.UniqueConstraint("order_id", name=op.f("uq_payment_attempts_order_id")),
    )
    op.create_index(
        "ix_payment_attempts_customer_id", "payment_attempts", ["customer_id"]
    )
    op.create_table(
        "payment_simulated_provider",
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(12), nullable=False),
        sa.Column("refunded", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "amount_cents > 0",
            name=op.f("ck_payment_simulated_provider_positive_amount"),
        ),
        sa.CheckConstraint(
            "outcome IN ('unknown', 'success', 'failure')",
            name=op.f("ck_payment_simulated_provider_outcome"),
        ),
        sa.CheckConstraint(
            "refunded IN (0, 1)",
            name=op.f("ck_payment_simulated_provider_refunded_boolean"),
        ),
        sa.PrimaryKeyConstraint(
            "payment_id", name=op.f("pk_payment_simulated_provider")
        ),
    )
    op.create_table(
        "payment_outbox",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.String(40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("published_at", sa.String(40), nullable=True),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_payment_outbox")),
    )
    op.create_index(
        "ix_payment_outbox_aggregate_id", "payment_outbox", ["aggregate_id"]
    )


def downgrade() -> None:
    op.drop_table("payment_outbox")
    op.drop_table("payment_simulated_provider")
    op.drop_table("payment_attempts")
