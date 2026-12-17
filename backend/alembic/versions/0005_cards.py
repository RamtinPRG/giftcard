"""Create Gift Cards, simulated delivery receipts, and outbox."""

import sqlalchemy as sa
from alembic import op

revision = "0005_cards"
down_revision = "0004_payment"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cards_gift_cards",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("order_item_id", sa.Uuid(), nullable=False),
        sa.Column("unit_index", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("denomination_cents", sa.Integer(), nullable=False),
        sa.Column("recipient", sa.String(320), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("code", sa.String(128), nullable=True),
        sa.Column("issued_at", sa.String(40), nullable=True),
        sa.Column("delivered_at", sa.String(40), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cards_gift_cards")),
        sa.UniqueConstraint("code", name=op.f("uq_cards_gift_cards_code")),
        sa.UniqueConstraint(
            "order_item_id", "unit_index", name="uq_cards_gift_cards_order_unit"
        ),
        sa.CheckConstraint(
            "unit_index >= 0 AND unit_index < 100",
            name=op.f("ck_cards_gift_cards_unit_index"),
        ),
        sa.CheckConstraint(
            "denomination_cents > 0",
            name=op.f("ck_cards_gift_cards_positive_denomination"),
        ),
        sa.CheckConstraint(
            "status IN ('pending_issuance', 'issued', 'delivered', 'expired')",
            name=op.f("ck_cards_gift_cards_status"),
        ),
    )
    op.create_index("ix_cards_gift_cards_order_id", "cards_gift_cards", ["order_id"])
    op.create_index(
        "ix_cards_gift_cards_customer_id", "cards_gift_cards", ["customer_id"]
    )
    op.create_table(
        "cards_simulated_delivery",
        sa.Column("card_id", sa.Uuid(), nullable=False),
        sa.Column("recipient", sa.String(320), nullable=False),
        sa.Column("code_digest", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.String(40), nullable=False),
        sa.PrimaryKeyConstraint("card_id", name=op.f("pk_cards_simulated_delivery")),
    )
    op.create_table(
        "cards_outbox",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.String(40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("published_at", sa.String(40), nullable=True),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_cards_outbox")),
    )
    op.create_index("ix_cards_outbox_aggregate_id", "cards_outbox", ["aggregate_id"])


def downgrade() -> None:
    op.drop_table("cards_outbox")
    op.drop_table("cards_simulated_delivery")
    op.drop_table("cards_gift_cards")
