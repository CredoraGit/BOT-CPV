"""Workflow: next actions, DNC checks, bot calls and their settings"""

import sqlalchemy as sa

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("processes", sa.Column("bot_process_id", sa.Integer()))
    op.add_column("cpv_masters", sa.Column("bot_campaign_id", sa.Integer()))
    op.add_column("cpv_masters", sa.Column("bot_file_name", sa.String(255)))
    for name in ("bot_card_name_field", "bot_sales_agent_field", "bot_agent_code_field"):
        op.add_column("cpv_masters", sa.Column(name, sa.String(100)))

    for column in (
        sa.Column("next_action_at", sa.DateTime(timezone=True)),
        sa.Column("tries", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("failure_reason", sa.String(30)),
        sa.Column("mobile_fingerprint", sa.String(64)),
        sa.Column("dnc_status", sa.String(20)),
        sa.Column("round_no", sa.SmallInteger(), server_default="1", nullable=False),
    ):
        op.add_column("cases", column)
    # Cases received before this update start now.
    op.execute("UPDATE cases SET next_action_at = now() WHERE status = 'RECEIVED'")
    op.create_check_constraint(
        "ck_cases_failure_reason",
        "cases",
        "(status = 'TECH_ERROR') = (failure_reason IS NOT NULL)",
    )
    op.create_index(
        "ix_cases_next_action_at",
        "cases",
        ["next_action_at"],
        postgresql_where=sa.text("next_action_at IS NOT NULL"),
    )

    op.create_table(
        "dnc_checks",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("case_id", sa.BigInteger(), nullable=False),
        sa.Column("mobile_fingerprint", sa.String(64), nullable=False),
        sa.Column("result", sa.String(20), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_dnc_checks"),
        sa.ForeignKeyConstraint(
            ["case_id"], ["cases.id"], name="fk_dnc_checks_case_id_cases", ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "result IN ('LISTED', 'NOT_LISTED', 'NO_DATA')", name="ck_dnc_checks_result"
        ),
    )
    op.create_index("ix_dnc_checks_case_id", "dnc_checks", ["case_id"])
    op.create_index(
        "ix_dnc_checks_mobile_fingerprint_checked_at",
        "dnc_checks",
        ["mobile_fingerprint", "checked_at"],
    )

    op.create_table(
        "bot_call_attempts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("case_id", sa.BigInteger(), nullable=False),
        sa.Column("process_id", sa.BigInteger(), nullable=False),
        sa.Column("round_no", sa.SmallInteger(), nullable=False),
        sa.Column("attempt_no", sa.SmallInteger(), nullable=False),
        sa.Column("mobile_fingerprint", sa.String(64), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("vendor_record_id", sa.String(100)),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_bot_call_attempts"),
        sa.ForeignKeyConstraint(
            ["case_id"], ["cases.id"], name="fk_bot_call_attempts_case_id_cases", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["process_id"], ["processes.id"], name="fk_bot_call_attempts_process_id_processes"
        ),
        sa.UniqueConstraint(
            "case_id",
            "round_no",
            "attempt_no",
            name="uq_bot_call_attempts_case_id_round_no_attempt_no",
        ),
    )
    # One open call per number, guaranteed by the database itself.
    op.create_index(
        "uq_bot_call_attempts_open_number",
        "bot_call_attempts",
        ["mobile_fingerprint"],
        unique=True,
        postgresql_where=sa.text("state IN ('REQUESTING', 'WAITING')"),
    )
    op.create_index(
        "ix_bot_call_attempts_mobile_requested",
        "bot_call_attempts",
        ["mobile_fingerprint", "requested_at"],
    )


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead: going back would delete call history.")
