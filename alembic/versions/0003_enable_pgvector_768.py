"""Enable pgvector extension, native vector(768) storage, and HNSW cosine index.

Revision ID: 0003_enable_pgvector_768
Revises: 0002_patient_chat_tables
Create Date: 2026-12-01
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0003_enable_pgvector_768"
down_revision: str | Sequence[str] | None = "0002_patient_chat_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HNSW_INDEX_NAME = "ix_clinical_embeddings_embedding_hnsw_cosine"


def upgrade() -> None:
    # 1. Enable pgvector extension idempotently
    op.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector;"))

    # 2. Convert clinical_embeddings.embedding to native vector(768) matching local nomic-embed-text
    op.execute(
        sa.text(
            """
            ALTER TABLE clinical_embeddings
            ALTER COLUMN embedding TYPE vector(768)
            USING CASE
                WHEN embedding IS NULL THEN NULL
                ELSE embedding::vector(768)
            END;
            """
        )
    )

    # 3. Create HNSW cosine similarity index for fast patient-scoped vector search
    op.execute(
        sa.text(
            f"""
            CREATE INDEX IF NOT EXISTS {HNSW_INDEX_NAME}
            ON clinical_embeddings
            USING hnsw (embedding vector_cosine_ops);
            """
        )
    )


def downgrade() -> None:
    op.execute(sa.text(f"DROP INDEX IF EXISTS {HNSW_INDEX_NAME};"))
    op.execute(
        sa.text(
            """
            ALTER TABLE clinical_embeddings
            ALTER COLUMN embedding TYPE DOUBLE PRECISION[]
            USING CASE
                WHEN embedding IS NULL THEN NULL
                ELSE embedding::real[]::double precision[]
            END;
            """
        )
    )
