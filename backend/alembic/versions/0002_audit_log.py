"""Permanent audit log"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import context, op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),
        sa.Column("actor_type", sa.String(20), nullable=False),
        sa.Column("actor_id", sa.String(50)),
        sa.Column("actor_name", sa.String(200), nullable=False),
        sa.Column("action", sa.String(50), nullable=False),
        sa.Column("entity_type", sa.String(50)),
        sa.Column("entity_id", sa.String(50)),
        sa.Column("process_id", sa.BigInteger()),
        sa.Column("field", sa.String(200)),
        sa.Column("old_value", sa.Text()),
        sa.Column("new_value", sa.Text()),
        sa.Column("details", postgresql.JSONB()),
        sa.Column("ip", postgresql.INET()),
        sa.PrimaryKeyConstraint("id", name="pk_audit_log"),
    )
    op.create_index("ix_audit_log_occurred_at", "audit_log", ["occurred_at"])
    op.create_index("ix_audit_log_entity", "audit_log", ["entity_type", "entity_id"])

    # Protection 1: the application may read and add, nothing else.
    # It cannot choose the time or number of an entry either, so nothing can be backdated.
    user = op.get_bind().dialect.identifier_preparer.quote(context.config.attributes["app_user"])
    op.execute(f"REVOKE ALL ON audit_log FROM {user}")
    op.execute(
        "GRANT SELECT, INSERT (actor_type, actor_id, actor_name, action, entity_type, entity_id, "
        f"process_id, field, old_value, new_value, details, ip) ON audit_log TO {user}"
    )

    # Protection 2: refused for every login, including the database owner.
    op.execute(
        """
        CREATE FUNCTION refuse_audit_log_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log entries cannot be changed or deleted'
                USING ERRCODE = 'insufficient_privilege';
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_log_is_permanent
        BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_log
        FOR EACH STATEMENT EXECUTE FUNCTION refuse_audit_log_change()
        """
    )


def downgrade() -> None:
    raise NotImplementedError("The audit log is permanent and is never removed.")
