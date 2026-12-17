"""Indexes that keep the dashboard fast while many cases arrive"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_cases_status", "cases", ["status", "cpv_master_id", "process_id"])
    op.create_index("ix_bot_call_attempts_requested_at", "bot_call_attempts", ["requested_at"])


def downgrade() -> None:
    op.drop_index("ix_bot_call_attempts_requested_at", "bot_call_attempts")
    op.drop_index("ix_cases_status", "cases")
