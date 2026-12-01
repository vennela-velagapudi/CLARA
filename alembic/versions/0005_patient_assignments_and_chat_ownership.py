"""Add doctor_patient_assignments and per-user chat ownership with legacy safeguard.

Revision ID: 0005_patient_access_and_chat
Revises: 0004_auth_users_and_sessions
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0005_patient_access_and_chat"
down_revision: str | Sequence[str] | None = "0004_auth_users_and_sessions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Create doctor_patient_assignments table (concurrency-safe partial unique index on active rows)
    op.create_table(
        "doctor_patient_assignments",
        sa.Column("assignment_id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("doctor_user_id", sa.BigInteger(), nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("assigned_by_user_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["doctor_user_id"],
            ["users.user_id"],
            name="fk_doctor_patient_assignments_doctor_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["subject_id"],
            ["patients.subject_id"],
            name="fk_doctor_patient_assignments_subject_id_patients",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_by_user_id"],
            ["users.user_id"],
            name="fk_doctor_patient_assignments_assigned_by_user_id_users",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("assignment_id", name="pk_doctor_patient_assignments"),
    )
    op.create_index(
        "uq_doctor_patient_assignments_active",
        "doctor_patient_assignments",
        ["doctor_user_id", "subject_id"],
        unique=True,
        postgresql_where=sa.text("is_active IS TRUE"),
    )
    op.create_index(
        "ix_doctor_patient_assignments_doctor_active",
        "doctor_patient_assignments",
        ["doctor_user_id", "is_active"],
        unique=False,
    )
    op.create_index(
        "ix_doctor_patient_assignments_subject_active",
        "doctor_patient_assignments",
        ["subject_id", "is_active"],
        unique=False,
    )
    op.create_index(
        "ix_doctor_patient_assignments_assigned_by",
        "doctor_patient_assignments",
        ["assigned_by_user_id"],
        unique=False,
    )

    # 2. Upgrade patient_chat_sessions for per-user ownership while preserving all legacy sessions
    op.add_column(
        "patient_chat_sessions",
        sa.Column("owner_user_id", sa.BigInteger(), nullable=True),
    )
    op.add_column(
        "patient_chat_sessions",
        sa.Column("is_legacy", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_foreign_key(
        "fk_patient_chat_sessions_owner_user_id_users",
        "patient_chat_sessions",
        "users",
        ["owner_user_id"],
        ["user_id"],
        ondelete="CASCADE",
    )

    # Preserve all pre-existing chat sessions explicitly as unassigned legacy records
    op.execute(
        sa.text("UPDATE patient_chat_sessions SET is_legacy = true WHERE owner_user_id IS NULL;")
    )

    # Drop legacy single-patient unique constraint so multiple clinicians own independent sessions
    op.drop_constraint(
        "uq_patient_chat_sessions_subject_id",
        "patient_chat_sessions",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_patient_chat_sessions_session_subject_owner",
        "patient_chat_sessions",
        ["session_id", "subject_id", "owner_user_id"],
    )
    op.create_index(
        "uq_patient_chat_sessions_owner_subject",
        "patient_chat_sessions",
        ["owner_user_id", "subject_id"],
        unique=True,
        postgresql_where=sa.text("owner_user_id IS NOT NULL"),
    )
    op.create_index(
        "uq_patient_chat_sessions_dev_subject",
        "patient_chat_sessions",
        ["subject_id"],
        unique=True,
        postgresql_where=sa.text("owner_user_id IS NULL AND is_legacy IS FALSE"),
    )
    op.create_index(
        "ix_patient_chat_sessions_owner_subject",
        "patient_chat_sessions",
        ["owner_user_id", "subject_id"],
        unique=False,
    )

    # 3. Upgrade patient_chat_messages with owner_user_id and composite ownership FK
    op.add_column(
        "patient_chat_messages",
        sa.Column("owner_user_id", sa.BigInteger(), nullable=True),
    )
    op.create_foreign_key(
        "fk_patient_chat_messages_owner_user_id_users",
        "patient_chat_messages",
        "users",
        ["owner_user_id"],
        ["user_id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_patient_chat_messages_session_subject_owner",
        "patient_chat_messages",
        "patient_chat_sessions",
        ["session_id", "subject_id", "owner_user_id"],
        ["session_id", "subject_id", "owner_user_id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_patient_chat_messages_owner_subject",
        "patient_chat_messages",
        ["owner_user_id", "subject_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_patient_chat_messages_owner_subject", table_name="patient_chat_messages")
    op.drop_constraint(
        "fk_patient_chat_messages_session_subject_owner",
        "patient_chat_messages",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_patient_chat_messages_owner_user_id_users",
        "patient_chat_messages",
        type_="foreignkey",
    )
    op.drop_column("patient_chat_messages", "owner_user_id")

    op.drop_index("ix_patient_chat_sessions_owner_subject", table_name="patient_chat_sessions")
    op.drop_index("uq_patient_chat_sessions_dev_subject", table_name="patient_chat_sessions")
    op.drop_index("uq_patient_chat_sessions_owner_subject", table_name="patient_chat_sessions")
    op.drop_constraint(
        "uq_patient_chat_sessions_session_subject_owner",
        "patient_chat_sessions",
        type_="unique",
    )
    op.drop_constraint(
        "fk_patient_chat_sessions_owner_user_id_users",
        "patient_chat_sessions",
        type_="foreignkey",
    )
    op.drop_column("patient_chat_sessions", "is_legacy")
    op.drop_column("patient_chat_sessions", "owner_user_id")
    op.create_unique_constraint(
        "uq_patient_chat_sessions_subject_id",
        "patient_chat_sessions",
        ["subject_id"],
    )

    op.drop_index(
        "ix_doctor_patient_assignments_assigned_by",
        table_name="doctor_patient_assignments",
    )
    op.drop_index(
        "ix_doctor_patient_assignments_subject_active",
        table_name="doctor_patient_assignments",
    )
    op.drop_index(
        "ix_doctor_patient_assignments_doctor_active",
        table_name="doctor_patient_assignments",
    )
    op.drop_index(
        "uq_doctor_patient_assignments_active",
        table_name="doctor_patient_assignments",
    )
    op.drop_table("doctor_patient_assignments")
