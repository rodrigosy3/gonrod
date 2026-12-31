"""0001_core_auth_audit_store

Revision ID: 0001_core_auth_audit_store
Revises:
Create Date: 2026-12-29 20:45:00.000000
"""

from collections.abc import Sequence
from datetime import time
from uuid import uuid4

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_core_auth_audit_store"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. users
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("username", sa.String(length=50), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("TRUE"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "role IN ('OWNER','ADMIN','CASHIER','WAITER','CUSTOMER')",
            name="ck_users_role",
        ),
    )
    op.create_index(
        "uq_users_username_active",
        "users",
        [sa.text("LOWER(username)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # 2. refresh_tokens
    op.create_table(
        "refresh_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column(
            "replaced_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("refresh_tokens.id"),
            nullable=True,
        ),
        sa.Column("device_label", sa.String(length=150), nullable=False),
        sa.Column("ip_address", sa.String(length=45), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )

    # 3. mcp_api_tokens
    op.create_table(
        "mcp_api_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column("token_prefix", sa.String(length=20), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )

    # 4. mcp_pending_actions
    op.create_table(
        "mcp_pending_actions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column(
            "mcp_token_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mcp_api_tokens.id"),
            nullable=False,
        ),
        sa.Column("action_type", sa.String(length=60), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("preview_summary", sa.Text(), nullable=False),
        sa.Column("cooldown_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )

    # 5. audit_logs (append-only)
    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "actor_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=True,
        ),
        sa.Column("actor_username", sa.String(length=50), nullable=False),
        sa.Column("actor_role", sa.String(length=20), nullable=False),
        sa.Column("source_channel", sa.String(length=15), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("entity_type", sa.String(length=50), nullable=False),
        sa.Column("entity_id", sa.String(length=64), nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "source_channel IN ('PWA','MCP','SYSTEM')",
            name="ck_audit_logs_source_channel",
        ),
    )
    op.create_index(
        "ix_audit_logs_created_at",
        "audit_logs",
        [sa.text("created_at DESC")],
        unique=False,
    )

    # 6. business_settings
    op.create_table(
        "business_settings",
        sa.Column(
            "id",
            sa.Integer(),
            primary_key=True,
            autoincrement=False,
            nullable=False,
        ),
        sa.Column(
            "timezone",
            sa.String(length=50),
            nullable=False,
            server_default=sa.text("'America/Lima'"),
        ),
        sa.Column(
            "business_day_cutoff_time",
            sa.Time(),
            nullable=False,
            server_default=sa.text("'02:00:00'"),
        ),
        sa.Column(
            "reference_open_time",
            sa.Time(),
            nullable=False,
            server_default=sa.text("'16:00:00'"),
        ),
        sa.Column(
            "reference_close_time",
            sa.Time(),
            nullable=False,
            server_default=sa.text("'23:00:00'"),
        ),
        sa.Column(
            "post_close_grace_minutes",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("30"),
        ),
        sa.Column(
            "non_working_days",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "default_opening_cash",
            sa.Numeric(precision=10, scale=2),
            nullable=False,
            server_default=sa.text("50.00"),
        ),
        sa.Column(
            "dough_shelf_life_days",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("3"),
        ),
        sa.Column(
            "telegram_reports_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("TRUE"),
        ),
        sa.Column(
            "negative_stock_alert_hours",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("6"),
        ),
        sa.Column(
            "mcp_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("TRUE"),
        ),
        sa.Column(
            "mcp_confirm_cooldown_seconds",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("4"),
        ),
        sa.Column(
            "updated_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=True,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("id = 1", name="ck_business_settings_singleton"),
        sa.CheckConstraint(
            "post_close_grace_minutes >= 0",
            name="ck_business_settings_grace_non_neg",
        ),
        sa.CheckConstraint(
            "default_opening_cash >= 0",
            name="ck_business_settings_opening_cash_non_neg",
        ),
        sa.CheckConstraint(
            "dough_shelf_life_days >= 1",
            name="ck_business_settings_shelf_life_min",
        ),
        sa.CheckConstraint(
            "negative_stock_alert_hours BETWEEN 1 AND 24",
            name="ck_business_settings_neg_stock_hours",
        ),
        sa.CheckConstraint(
            "mcp_confirm_cooldown_seconds BETWEEN 1 AND 60",
            name="ck_business_settings_mcp_cooldown",
        ),
    )

    # 7. report_schedules
    op.create_table(
        "report_schedules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("slot_code", sa.String(length=40), nullable=False, unique=True),
        sa.Column("trigger_mode", sa.String(length=20), nullable=False),
        sa.Column("scheduled_time", sa.Time(), nullable=True),
        sa.Column("report_scope", sa.String(length=20), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("TRUE"),
        ),
        sa.CheckConstraint(
            "trigger_mode IN ('HYBRID_CLOSE','FIXED_TIME')",
            name="ck_report_schedules_trigger_mode",
        ),
        sa.CheckConstraint(
            "report_scope IN ('CURRENT_DAY','PREVIOUS_DAY')",
            name="ck_report_schedules_report_scope",
        ),
    )

    # 8. store_sessions
    op.create_table(
        "store_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("opening_cash_amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column(
            "opened_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "opened_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "closed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=True,
        ),
        sa.Column("close_type", sa.String(length=20), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "opening_cash_amount >= 0",
            name="ck_store_sessions_opening_cash_non_neg",
        ),
        sa.CheckConstraint(
            "close_type IN ('MANUAL','AUTO_TIMEOUT')",
            name="ck_store_sessions_close_type",
        ),
    )
    op.create_index(
        "uq_store_sessions_single_open",
        "store_sessions",
        [sa.text("(1)")],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )

    # 9. store_pauses
    op.create_table(
        "store_pauses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(length=255), nullable=True),
        sa.Column(
            "started_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=False,
        ),
        sa.Column(
            "ended_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id"),
            nullable=True,
        ),
    )
    op.create_index(
        "uq_store_pauses_single_active",
        "store_pauses",
        [sa.text("(1)")],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )

    # Initial seeds
    op.execute(sa.text("INSERT INTO business_settings (id) VALUES (1)"))
    op.execute(
        sa.text(
            """
            INSERT INTO report_schedules (
                id, slot_code, trigger_mode, scheduled_time, report_scope, is_active
            )
            VALUES
                (:closing_id, 'CLOSING', 'HYBRID_CLOSE', NULL, 'CURRENT_DAY', TRUE),
                (:morning_id, 'MORNING', 'FIXED_TIME', :morning_time, 'PREVIOUS_DAY', FALSE)
            """
        ).bindparams(
            sa.bindparam("closing_id", value=uuid4(), type_=postgresql.UUID(as_uuid=True)),
            sa.bindparam("morning_id", value=uuid4(), type_=postgresql.UUID(as_uuid=True)),
            sa.bindparam("morning_time", value=time(8, 0, 0), type_=sa.Time()),
        )
    )


def downgrade() -> None:
    op.drop_index("uq_store_pauses_single_active", table_name="store_pauses")
    op.drop_table("store_pauses")

    op.drop_index("uq_store_sessions_single_open", table_name="store_sessions")
    op.drop_table("store_sessions")

    op.drop_table("report_schedules")
    op.drop_table("business_settings")

    op.drop_index("ix_audit_logs_created_at", table_name="audit_logs")
    op.drop_table("audit_logs")

    op.drop_table("mcp_pending_actions")
    op.drop_table("mcp_api_tokens")
    op.drop_table("refresh_tokens")

    op.drop_index("uq_users_username_active", table_name="users")
    op.drop_table("users")
