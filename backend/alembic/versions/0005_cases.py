"""Cases, their history, and keys for systems that call us"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

STATUSES = (
    "'RECEIVED', 'DNC_CHECK', 'BOT_CALL_QUEUED', 'BOT_CALL_IN_PROGRESS', 'CPV_CALL_FAILED', "
    "'EMAIL_CPV_QUEUED', 'EMAIL_CPV_SENT', 'MANUAL_REVIEW', 'TECH_ERROR', 'CPV_SUCCESS', "
    "'EMAIL_CPV_SUCCESS'"
)


def upgrade() -> None:
    op.create_table(
        "api_clients",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("scope", sa.String(20), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("key_prefix", sa.String(12), nullable=False),
        sa.Column(
            "allowed_process_ids",
            postgresql.ARRAY(sa.BigInteger()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "allowed_ips", postgresql.ARRAY(sa.String(50)), server_default="{}", nullable=False
        ),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.PrimaryKeyConstraint("id", name="pk_api_clients"),
        sa.UniqueConstraint("key_hash", name="uq_api_clients_key_hash"),
        sa.CheckConstraint("scope IN ('CASES')", name="ck_api_clients_scope"),
    )
    op.create_index(
        "uq_api_clients_active_name",
        "api_clients",
        ["name"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.create_table(
        "cases",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True, start=10001), nullable=False),
        sa.Column("process_id", sa.BigInteger(), nullable=False),
        sa.Column("cpv_master_id", sa.BigInteger(), nullable=False),
        sa.Column("submission_id", sa.String(100), nullable=False),
        sa.Column("field_values", sa.Text(), nullable=False),
        sa.Column("mobile", sa.Text()),
        sa.Column("email", sa.Text()),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("review_reason", sa.String(30)),
        sa.Column("inserted_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_cases"),
        sa.ForeignKeyConstraint(
            ["process_id"], ["processes.id"], name="fk_cases_process_id_processes"
        ),
        sa.ForeignKeyConstraint(
            ["cpv_master_id"], ["cpv_masters.id"], name="fk_cases_cpv_master_id_cpv_masters"
        ),
        sa.UniqueConstraint(
            "cpv_master_id", "submission_id", name="uq_cases_cpv_master_id_submission_id"
        ),
        sa.CheckConstraint(f"status IN ({STATUSES})", name="ck_cases_status"),
        sa.CheckConstraint(
            "(status = 'MANUAL_REVIEW') = (review_reason IS NOT NULL)",
            name="ck_cases_review_reason",
        ),
    )
    op.create_index("ix_cases_cpv_master_id_inserted_at", "cases", ["cpv_master_id", "inserted_at"])
    op.create_table(
        "case_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("case_id", sa.BigInteger(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("from_status", sa.String(30)),
        sa.Column("to_status", sa.String(30), nullable=False),
        sa.Column("reason", sa.String(30)),
        sa.Column("triggered_by", sa.String(200), nullable=False),
        sa.Column("details", postgresql.JSONB()),
        sa.PrimaryKeyConstraint("id", name="pk_case_events"),
        sa.ForeignKeyConstraint(
            ["case_id"], ["cases.id"], name="fk_case_events_case_id_cases", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_case_events_case_id", "case_events", ["case_id"])

    op.add_column("api_call_log", sa.Column("api_client_id", sa.BigInteger()))
    op.add_column("api_call_log", sa.Column("case_id", sa.BigInteger()))
    op.create_foreign_key(
        "fk_api_call_log_api_client_id_api_clients",
        "api_call_log",
        "api_clients",
        ["api_client_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_api_call_log_case_id_cases",
        "api_call_log",
        "cases",
        ["case_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_api_call_log_case_id", "api_call_log", ["case_id"])


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead: going back would delete cases.")
