"""Richer case list: booking date, last activity and finish time of every case (plan v2.5)"""

import sqlalchemy as sa

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

TYPES = ("TEXT", "MOBILE", "EMAIL", "CUSTOMER_NAME", "REFERENCE")
# op.f: the name exactly as written. Migration 0004 gave it the prefix twice.
NAME = "ck_cpv_master_fields_ck_cpv_master_fields_field_type"
# Received already has one (migration 0005).
INDEXES = ("last_activity_at", "booking_date")


def _types(values: tuple[str, ...]) -> str:
    return "field_type IN (" + ", ".join(f"'{value}'" for value in values) + ")"


def upgrade() -> None:
    op.add_column(
        "cases",
        sa.Column(
            "last_activity_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.add_column("cases", sa.Column("finished_at", sa.DateTime(timezone=True)))
    op.add_column("cases", sa.Column("booking_date", sa.Date()))
    # No CPV Master has a Booking date field yet, so only the two times are filled in.
    op.execute(
        "UPDATE cases SET last_activity_at = COALESCE("
        "(SELECT max(occurred_at) FROM case_events WHERE case_events.case_id = cases.id),"
        " updated_at)"
    )
    op.execute(
        "UPDATE cases SET finished_at = updated_at"
        " WHERE status IN ('CPV_SUCCESS', 'EMAIL_CPV_SENT', 'EMAIL_CPV_SUCCESS')"
    )
    for column in INDEXES:
        op.create_index(f"ix_cases_cpv_master_id_{column}", "cases", ["cpv_master_id", column])
    op.drop_constraint(op.f(NAME), "cpv_master_fields")
    op.create_check_constraint(op.f(NAME), "cpv_master_fields", _types((*TYPES, "BOOKING_DATE")))


def downgrade() -> None:
    # The older version knows no Booking date: such a field becomes an ordinary text field.
    op.execute("UPDATE cpv_master_fields SET field_type = 'TEXT' WHERE field_type = 'BOOKING_DATE'")
    op.drop_constraint(op.f(NAME), "cpv_master_fields")
    op.create_check_constraint(op.f(NAME), "cpv_master_fields", _types(TYPES))
    for column in INDEXES:
        op.drop_index(f"ix_cases_cpv_master_id_{column}", "cases")
    op.drop_column("cases", "booking_date")
    op.drop_column("cases", "finished_at")
    op.drop_column("cases", "last_activity_at")
