"""Users, sessions and process access"""

import sqlalchemy as sa

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def identity() -> sa.Column:
    return sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False)


def moment(name: str, nullable: bool = False, **options) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable, **options)


def flag(name: str, default: str | None = None) -> sa.Column:
    return sa.Column(name, sa.Boolean(), server_default=default, nullable=False)


def upgrade() -> None:
    op.create_table(
        "processes",
        identity(),
        sa.Column("name", sa.String(100), nullable=False),
        flag("is_active", "true"),
        sa.PrimaryKeyConstraint("id", name="pk_processes"),
        sa.UniqueConstraint("name", name="uq_processes_name"),
    )
    op.create_table(
        "users",
        identity(),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("description", sa.String(500), server_default="", nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        flag("is_active", "true"),
        moment("created_at", server_default=sa.text("now()")),
        sa.Column("password_hash", sa.String(200), nullable=False),
        flag("must_change_password"),
        moment("temp_password_expires_at", nullable=True),
        sa.Column("mfa_secret", sa.Text()),
        flag("mfa_enabled", "false"),
        sa.Column("mfa_last_slot", sa.BigInteger()),
        sa.Column("failed_logins", sa.Integer(), server_default="0", nullable=False),
        moment("locked_until", nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.CheckConstraint("role IN ('ADMIN', 'USER')", name="ck_users_role"),
        sa.CheckConstraint("email = lower(email)", name="ck_users_email_lowercase"),
        sa.CheckConstraint("NOT mfa_enabled OR mfa_secret IS NOT NULL", name="ck_users_mfa_secret"),
    )
    op.create_table(
        "user_process_access",
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("process_id", sa.BigInteger(), nullable=False),
        flag("can_view_masked", "false"),
        sa.PrimaryKeyConstraint("user_id", "process_id", name="pk_user_process_access"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_user_process_access_user_id_users"
        ),
        sa.ForeignKeyConstraint(
            ["process_id"], ["processes.id"], name="fk_user_process_access_process_id_processes"
        ),
    )
    op.create_table(
        "user_sessions",
        identity(),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        flag("mfa_verified", "false"),
        moment("created_at"),
        moment("last_seen_at"),
        moment("expires_at"),
        sa.PrimaryKeyConstraint("id", name="pk_user_sessions"),
        sa.UniqueConstraint("token_hash", name="uq_user_sessions_token_hash"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_user_sessions_user_id_users"),
    )
    op.create_index("ix_user_sessions_user_id", "user_sessions", ["user_id"])
    op.create_index("ix_user_sessions_expires_at", "user_sessions", ["expires_at"])


def downgrade() -> None:
    for table in ("user_sessions", "user_process_access", "users", "processes"):
        op.drop_table(table)
