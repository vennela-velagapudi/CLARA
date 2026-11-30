"""Add patient-scoped persistent chatbot session and message tables.

Revision ID: 0002_patient_chat_tables
Revises: 0001_initial_mimic_iv
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0002_patient_chat_tables"
down_revision: str | Sequence[str] | None = "0001_initial_mimic_iv"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "patient_chat_sessions",
        sa.Column("session_id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["subject_id"],
            ["patients.subject_id"],
            name="fk_patient_chat_sessions_subject_id_patients",
        ),
        sa.PrimaryKeyConstraint("session_id", name="pk_patient_chat_sessions"),
        sa.UniqueConstraint("subject_id", name="uq_patient_chat_sessions_subject_id"),
        sa.UniqueConstraint(
            "session_id",
            "subject_id",
            name="uq_patient_chat_sessions_session_subject",
        ),
    )
    op.create_index(
        "ix_patient_chat_sessions_subject_id",
        "patient_chat_sessions",
        ["subject_id"],
        unique=False,
    )

    op.create_table(
        "patient_chat_messages",
        sa.Column("message_id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.BigInteger(), nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("answer_status", sa.String(length=32), nullable=True),
        sa.Column("generation_mode", sa.String(length=40), nullable=True),
        sa.Column("model_used", sa.String(length=128), nullable=True),
        sa.Column("fallback_reason", sa.Text(), nullable=True),
        sa.Column(
            "routed_domains_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "direct_facts_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "derived_observations_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "missing_info_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "cited_references_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "evidence_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["subject_id"],
            ["patients.subject_id"],
            name="fk_patient_chat_messages_subject_id_patients",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "subject_id"],
            ["patient_chat_sessions.session_id", "patient_chat_sessions.subject_id"],
            name="fk_patient_chat_messages_session_subject",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("message_id", name="pk_patient_chat_messages"),
    )
    op.create_index(
        "ix_patient_chat_messages_subject_created",
        "patient_chat_messages",
        ["subject_id", "created_at", "message_id"],
        unique=False,
    )
    op.create_index(
        "ix_patient_chat_messages_session_created",
        "patient_chat_messages",
        ["session_id", "created_at", "message_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_patient_chat_messages_session_created", table_name="patient_chat_messages")
    op.drop_index("ix_patient_chat_messages_subject_created", table_name="patient_chat_messages")
    op.drop_table("patient_chat_messages")
    op.drop_index("ix_patient_chat_sessions_subject_id", table_name="patient_chat_sessions")
    op.drop_table("patient_chat_sessions")
