"""0005_limit_extra_cheese_qty

Revision ID: 0005_limit_extra_cheese_qty
Revises: 0004_report_deliveries
Create Date: 2027-01-02 00:15:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005_limit_extra_cheese_qty"
down_revision: str | None = "0004_report_deliveries"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Normalize any legacy order_items row with extra_cheese_qty > 1 before applying CHECK
    op.execute("UPDATE order_items SET extra_cheese_qty = 1 WHERE extra_cheese_qty > 1")

    op.drop_constraint(
        "ck_order_items_extra_cheese_qty_non_neg",
        "order_items",
        type_="check",
    )
    op.create_check_constraint(
        "ck_order_items_extra_cheese_qty_binary",
        "order_items",
        "extra_cheese_qty IN (0, 1)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_order_items_extra_cheese_qty_binary",
        "order_items",
        type_="check",
    )
    op.create_check_constraint(
        "ck_order_items_extra_cheese_qty_non_neg",
        "order_items",
        "extra_cheese_qty >= 0",
    )
