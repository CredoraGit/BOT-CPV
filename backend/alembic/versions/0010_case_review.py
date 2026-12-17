"""Case search, corrections and comments"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cases",
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.add_column(
        "cases",
        sa.Column(
            "search_tokens", postgresql.ARRAY(sa.BigInteger()), server_default="{}", nullable=False
        ),
    )
    op.create_index("ix_cases_updated_at", "cases", ["updated_at"])
    op.create_index("ix_cases_cpv_master_id_updated_at", "cases", ["cpv_master_id", "updated_at"])
    op.create_index("ix_cases_search_tokens", "cases", ["search_tokens"], postgresql_using="gin")
    op.create_table(
        "case_edits",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("event_id", sa.BigInteger(), nullable=False),
        sa.Column("field", sa.String(100), nullable=False),
        sa.Column("old_value", sa.Text(), nullable=False),
        sa.Column("new_value", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["event_id"], ["case_events.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_case_edits_event_id", "case_edits", ["event_id"])
    op.create_table(
        "case_comments",
        sa.Column("event_id", sa.BigInteger(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(["event_id"], ["case_events.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("event_id"),
    )


def downgrade() -> None:
    op.drop_table("case_comments")
    op.drop_table("case_edits")
    op.drop_index("ix_cases_search_tokens", "cases")
    op.drop_index("ix_cases_cpv_master_id_updated_at", "cases")
    op.drop_index("ix_cases_updated_at", "cases")
    op.drop_column("cases", "search_tokens")
    op.drop_column("cases", "updated_at")
