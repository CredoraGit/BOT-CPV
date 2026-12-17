"""Emails sent by the Email CPV step"""

import sqlalchemy as sa

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "email_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.BigInteger(), nullable=False),
        sa.Column("round_no", sa.SmallInteger(), nullable=False),
        # Encrypted
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_email_attempts"),
        sa.ForeignKeyConstraint(
            ["case_id"], ["cases.id"], name="fk_email_attempts_case_id_cases", ondelete="CASCADE"
        ),
    )
    op.create_index("ix_email_attempts_case_id", "email_attempts", ["case_id"])
    # One email per round, guaranteed by the database itself.
    op.create_index(
        "uq_email_attempts_one_per_round",
        "email_attempts",
        ["case_id", "round_no"],
        unique=True,
        postgresql_where=sa.text("state IN ('SENDING', 'SENT')"),
    )


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead: going back would delete email history.")
