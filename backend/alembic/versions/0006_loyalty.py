"""Create Loyalty accounts and per-order outcome ledger."""

import sqlalchemy as sa
from alembic import op

revision = "0006_loyalty"
down_revision = "0005_cards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "loyalty_accounts",
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("balance", sa.Integer(), nullable=False),
        sa.CheckConstraint("balance >= 0", name=op.f("ck_loyalty_accounts_balance")),
        sa.PrimaryKeyConstraint("customer_id", name=op.f("pk_loyalty_accounts")),
    )
    op.create_table(
        "loyalty_ledger",
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("subtotal_cents", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("earned", sa.Integer(), nullable=False),
        sa.Column("payable_cents", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.CheckConstraint(
            "points >= 0 AND points % 100 = 0", name=op.f("ck_loyalty_ledger_points")
        ),
        sa.CheckConstraint("earned >= 0", name=op.f("ck_loyalty_ledger_earned")),
        sa.CheckConstraint(
            "subtotal_cents > 0", name=op.f("ck_loyalty_ledger_subtotal")
        ),
        sa.CheckConstraint("payable_cents > 0", name=op.f("ck_loyalty_ledger_payable")),
        sa.CheckConstraint(
            "status IN ('reserved', 'consumed', 'released')",
            name=op.f("ck_loyalty_ledger_status"),
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["loyalty_accounts.customer_id"],
            name=op.f("fk_loyalty_ledger_customer_id_loyalty_accounts"),
        ),
        sa.PrimaryKeyConstraint("order_id", name=op.f("pk_loyalty_ledger")),
    )
    op.create_index("ix_loyalty_ledger_customer_id", "loyalty_ledger", ["customer_id"])


def downgrade() -> None:
    op.drop_table("loyalty_ledger")
    op.drop_table("loyalty_accounts")
