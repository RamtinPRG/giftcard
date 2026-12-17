"""Create Ordering carts, orders and transactional outbox."""

import sqlalchemy as sa
from alembic import op

revision = "0003_ordering"
down_revision = "0002_catalog"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ordering_carts",
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("lines", sa.JSON(), nullable=False),
        sa.CheckConstraint("revision >= 0", name=op.f("ck_ordering_carts_revision")),
        sa.PrimaryKeyConstraint("customer_id", name=op.f("pk_ordering_carts")),
    )
    op.create_table(
        "ordering_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("cart_revision", sa.Integer(), nullable=False),
        sa.Column("request_key", sa.String(128), nullable=False),
        sa.Column("placed_at", sa.String(40), nullable=False),
        sa.Column("lines", sa.JSON(), nullable=False),
        sa.Column("discount_cents", sa.Integer(), nullable=False),
        sa.Column("reserved_points", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("cancellation_reason", sa.String(40), nullable=True),
        sa.Column("delivered", sa.JSON(), nullable=False),
        sa.UniqueConstraint(
            "customer_id", "cart_revision", name=op.f("uq_ordering_orders_customer_id")
        ),
        sa.UniqueConstraint(
            "customer_id",
            "request_key",
            name=op.f("uq_ordering_orders_customer_request"),
        ),
        sa.UniqueConstraint("payment_id", name=op.f("uq_ordering_orders_payment_id")),
        sa.CheckConstraint(
            "cart_revision >= 0", name=op.f("ck_ordering_orders_cart_revision")
        ),
        sa.CheckConstraint(
            "discount_cents >= 0", name=op.f("ck_ordering_orders_discount")
        ),
        sa.CheckConstraint(
            "reserved_points >= 0", name=op.f("ck_ordering_orders_points")
        ),
        sa.CheckConstraint(
            "status IN ('pending_payment', 'paid', 'cancelled', 'fulfilled')",
            name=op.f("ck_ordering_orders_status"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ordering_orders")),
    )
    op.create_index(
        "ix_ordering_orders_customer_id", "ordering_orders", ["customer_id"]
    )
    op.create_table(
        "ordering_outbox",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.String(40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("published_at", sa.String(40), nullable=True),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_ordering_outbox")),
    )
    op.create_index(
        "ix_ordering_outbox_aggregate_id", "ordering_outbox", ["aggregate_id"]
    )


def downgrade() -> None:
    op.drop_table("ordering_outbox")
    op.drop_table("ordering_orders")
    op.drop_table("ordering_carts")
