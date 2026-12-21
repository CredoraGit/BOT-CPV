"""Customer callbacks: a new status and the time the customer asked for (plan v2.4)"""

import sqlalchemy as sa

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

OLD = (
    "RECEIVED", "DNC_CHECK", "BOT_CALL_QUEUED", "BOT_CALL_IN_PROGRESS", "CPV_CALL_FAILED",
    "EMAIL_CPV_QUEUED", "EMAIL_CPV_SENT", "MANUAL_REVIEW", "TECH_ERROR", "CPV_SUCCESS",
    "EMAIL_CPV_SUCCESS",
)  # fmt: skip
NEW = (*OLD, "CALLBACK_SCHEDULED")


# op.f: the name exactly as written. Migration 0005 gave it the prefix twice.
NAME = "ck_cases_ck_cases_status"


def _statuses(values: tuple[str, ...]) -> str:
    return "status IN (" + ", ".join(f"'{value}'" for value in values) + ")"


def upgrade() -> None:
    op.add_column("bot_call_attempts", sa.Column("callback_at", sa.DateTime(timezone=True)))
    op.add_column("bot_call_attempts", sa.Column("callback_note", sa.Text()))
    op.add_column(
        "bot_call_attempts",
        sa.Column("customer_requested", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.drop_constraint(op.f(NAME), "cases")
    op.create_check_constraint(op.f(NAME), "cases", _statuses(NEW))


def downgrade() -> None:
    # The older version knows no callbacks: these cases wait for an ordinary retry instead.
    op.execute(
        "UPDATE cases SET status = 'CPV_CALL_FAILED', next_action_at = now() "
        "WHERE status = 'CALLBACK_SCHEDULED'"
    )
    op.drop_constraint(op.f(NAME), "cases")
    op.create_check_constraint(op.f(NAME), "cases", _statuses(OLD))
    op.drop_column("bot_call_attempts", "customer_requested")
    op.drop_column("bot_call_attempts", "callback_note")
    op.drop_column("bot_call_attempts", "callback_at")
