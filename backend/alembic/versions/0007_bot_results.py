"""Results of bot calls, transcripts and keys for the calling system"""

import sqlalchemy as sa

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # op.f: the name exactly as written. Migration 0005 left it out, so the prefix is there twice.
    op.drop_constraint(op.f("ck_api_clients_ck_api_clients_scope"), "api_clients")
    op.create_check_constraint(
        op.f("ck_api_clients_scope"), "api_clients", "scope IN ('CASES', 'BOT_RESULT')"
    )
    for column in (
        sa.Column("result_at", sa.DateTime(timezone=True)),
        sa.Column("call_outcome", sa.String(20)),
        sa.Column("disposition", sa.String(20)),
        # Encrypted
        sa.Column("failure_reason", sa.Text()),
        sa.Column("duration_seconds", sa.Integer()),
    ):
        op.add_column("bot_call_attempts", column)
    op.create_table(
        "transcripts",
        sa.Column("bot_call_attempt_id", sa.BigInteger(), nullable=False),
        # Encrypted
        sa.Column("content", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("bot_call_attempt_id", name="pk_transcripts"),
        sa.ForeignKeyConstraint(
            ["bot_call_attempt_id"],
            ["bot_call_attempts.id"],
            name="fk_transcripts_bot_call_attempt_id_bot_call_attempts",
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead: going back would delete call results.")
