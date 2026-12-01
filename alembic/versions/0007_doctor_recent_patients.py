"""Add doctor_recent_patients table for persistent per-doctor recently opened patients.

Revision ID: 0007_doctor_recent_patients
Revises: 0006_audit_and_rate_limits
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0007_doctor_recent_patients"
down_revision: str | Sequence[str] | None = "0006_audit_and_rate_limits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "doctor_recent_patients",
        sa.Column("activity_id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("doctor_user_id", sa.BigInteger(), nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "last_opened_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["doctor_user_id"],
            ["users.user_id"],
            name="fk_doctor_recent_patients_doctor_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["subject_id"],
            ["patients.subject_id"],
            name="fk_doctor_recent_patients_subject_id_patients",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("activity_id", name="pk_doctor_recent_patients"),
        sa.UniqueConstraint(
            "doctor_user_id",
            "subject_id",
            name="uq_doctor_recent_patients_doctor_subject",
        ),
    )
    op.create_index(
        "ix_doctor_recent_patients_doctor_opened",
        "doctor_recent_patients",
        ["doctor_user_id", "last_opened_at"],
        unique=False,
    )
    op.create_index(
        "ix_doctor_recent_patients_subject_id",
        "doctor_recent_patients",
        ["subject_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_doctor_recent_patients_subject_id", table_name="doctor_recent_patients")
    op.drop_index("ix_doctor_recent_patients_doctor_opened", table_name="doctor_recent_patients")
    op.drop_table("doctor_recent_patients")
