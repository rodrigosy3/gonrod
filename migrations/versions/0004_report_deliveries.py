"""0004_report_deliveries

Revision ID: 0004_report_deliveries
Revises: 0003_orders_resellables_cash_reminders
Create Date: 2026-12-30 19:35:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_report_deliveries"
down_revision: str | None = "0003_orders_resellables_cash_reminders"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "report_deliveries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("delivery_type", sa.String(length=30), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("slot_key", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=15), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("telegram_message_id", sa.String(length=50), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "delivery_type IN ('DAILY_SCHEDULED','MONTHLY_SUMMARY',"
            "'NEGATIVE_STOCK_ALERT','DOUGH_EXPIRY_ALERT',"
            "'LOW_BOX_ALERT','LOW_INGREDIENT_ALERT')",
            name="ck_report_deliveries_delivery_type",
        ),
        sa.CheckConstraint(
            "status IN ('PENDING','SENT','FAILED')",
            name="ck_report_deliveries_status",
        ),
        sa.CheckConstraint(
            "retry_count >= 0",
            name="ck_report_deliveries_retry_count_non_neg",
        ),
        sa.UniqueConstraint(
            "delivery_type",
            "business_date",
            "slot_key",
            name="uq_report_deliveries_type_date_slot",
        ),
    )


def downgrade() -> None:
    op.drop_table("report_deliveries")
