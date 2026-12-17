"""Create Catalog products with versioned prices and availability."""

import sqlalchemy as sa
from alembic import op

revision = "0002_catalog"
down_revision = "0001_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "catalog_products",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column("denomination_cents", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "price_cents > 0", name=op.f("ck_catalog_products_positive_price")
        ),
        sa.CheckConstraint(
            "denomination_cents > 0",
            name=op.f("ck_catalog_products_positive_denomination"),
        ),
        sa.CheckConstraint(
            "version > 0", name=op.f("ck_catalog_products_positive_version")
        ),
        sa.CheckConstraint(
            "active IN (0, 1)", name=op.f("ck_catalog_products_active_boolean")
        ),
        sa.CheckConstraint(
            "length(trim(name)) BETWEEN 1 AND 120",
            name=op.f("ck_catalog_products_name_length"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_catalog_products")),
    )


def downgrade() -> None:
    op.drop_table("catalog_products")
