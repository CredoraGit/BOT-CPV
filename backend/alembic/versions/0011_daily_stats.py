"""Totals per day, which stay when the cases are deleted."""

import sqlalchemy as sa

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

NUMBERS = (
    "cases",
    "dnc_hits",
    "called_cases",
    "calls",
    "answered_calls",
    "connected_calls",
    "timed_calls",
)


def upgrade() -> None:
    op.create_table(
        "daily_stats",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("process_id", sa.BigInteger(), nullable=False),
        sa.Column("cpv_master_id", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("reason", sa.String(30), nullable=False),
        *(sa.Column(name, sa.Integer(), nullable=False) for name in NUMBERS),
        sa.Column("call_seconds", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["process_id"], ["processes.id"]),
        sa.ForeignKeyConstraint(["cpv_master_id"], ["cpv_masters.id"]),
        sa.PrimaryKeyConstraint("day", "cpv_master_id", "status", "reason"),
    )
    op.create_index("ix_cases_inserted_at", "cases", ["inserted_at"])


def downgrade() -> None:
    op.drop_index("ix_cases_inserted_at", "cases")
    op.drop_table("daily_stats")
