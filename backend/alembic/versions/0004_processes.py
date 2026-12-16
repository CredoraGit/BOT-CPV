"""Process settings, Email CPV API, CPV Masters and their fields, API call log"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    def column(name: str, type_: sa.types.TypeEngine, default: str) -> sa.Column:
        return sa.Column(name, type_, server_default=default, nullable=False)

    for new in (
        column("description", sa.String(500), ""),
        column("dnc_enabled", sa.Boolean(), "true"),
        column("retry_count", sa.SmallInteger(), "2"),
        column("retry_gap_minutes", sa.SmallInteger(), "60"),
        column("calling_days", postgresql.ARRAY(sa.SmallInteger()), "{}"),
        column("calling_from", sa.Time(), "09:00"),
        column("calling_to", sa.Time(), "18:00"),
    ):
        op.add_column("processes", new)
    for name, rule in {
        "retry_count": "retry_count BETWEEN 0 AND 2",
        "retry_gap": "retry_gap_minutes BETWEEN 5 AND 1440",
        "calling_days": "calling_days <@ ARRAY[1,2,3,4,5,6,7]::smallint[]",
        "calling_hours": "calling_from < calling_to",
    }.items():
        op.create_check_constraint(f"ck_processes_{name}", "processes", rule)
    # "ENBD" and "enbd" must not both exist.
    op.drop_constraint("uq_processes_name", "processes")
    op.create_index("uq_processes_name_lower", "processes", [sa.text("lower(name)")], unique=True)

    op.create_table(
        "process_apis",
        sa.Column("process_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        column("description", sa.String(500), ""),
        sa.Column("raw_request", sa.Text(), nullable=False),
        sa.Column("last_test_at", sa.DateTime(timezone=True)),
        sa.Column("last_test_ok", sa.Boolean()),
        sa.PrimaryKeyConstraint("process_id", name="pk_process_apis"),
        sa.ForeignKeyConstraint(
            ["process_id"], ["processes.id"], name="fk_process_apis_process_id_processes"
        ),
    )
    op.create_table(
        "cpv_masters",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("process_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        column("description", sa.String(500), ""),
        column("is_active", sa.Boolean(), "true"),
        sa.PrimaryKeyConstraint("id", name="pk_cpv_masters"),
        sa.ForeignKeyConstraint(
            ["process_id"], ["processes.id"], name="fk_cpv_masters_process_id_processes"
        ),
    )
    op.create_index(
        "uq_cpv_masters_name_lower",
        "cpv_masters",
        ["process_id", sa.text("lower(name)")],
        unique=True,
    )
    op.create_table(
        "cpv_master_fields",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("cpv_master_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("field_type", sa.String(20), nullable=False),
        sa.Column("is_masked", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.SmallInteger(), nullable=False),
        column("is_removed", sa.Boolean(), "false"),
        sa.PrimaryKeyConstraint("id", name="pk_cpv_master_fields"),
        sa.ForeignKeyConstraint(
            ["cpv_master_id"],
            ["cpv_masters.id"],
            name="fk_cpv_master_fields_cpv_master_id_cpv_masters",
        ),
        sa.UniqueConstraint(
            "cpv_master_id", "name", name="uq_cpv_master_fields_cpv_master_id_name"
        ),
        sa.CheckConstraint(
            "field_type IN ('TEXT', 'MOBILE', 'EMAIL', 'CUSTOMER_NAME', 'REFERENCE')",
            name="ck_cpv_master_fields_field_type",
        ),
    )

    op.create_table(
        "api_call_log",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("api", sa.String(20), nullable=False),
        sa.Column("process_id", sa.BigInteger()),
        sa.Column("endpoint", sa.String(2000), nullable=False),
        sa.Column("http_status", sa.Integer()),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("request", sa.Text(), nullable=False),
        sa.Column("response", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_api_call_log"),
        sa.ForeignKeyConstraint(
            ["process_id"], ["processes.id"], name="fk_api_call_log_process_id_processes"
        ),
    )
    op.create_index("ix_api_call_log_occurred_at", "api_call_log", ["occurred_at"])


def downgrade() -> None:
    raise NotImplementedError("Restore a backup instead: going back would delete configuration.")
