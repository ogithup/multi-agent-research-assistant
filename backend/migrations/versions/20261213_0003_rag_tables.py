"""RAG tables: chunks, uploads, evidence, citations, reports.embedding (S3-MU-1, issue #104)

- chunks: shared ~800-token slices of sources, BGE-M3 vector(1024); hybrid search indexes
  (GIN full text + HNSW cosine) for app.rag.retriever.
- uploads: private PDFs; server-side owner of the upload's source row.
- evidence / citations: per-job quotes and which of them back each report citation [n].
- reports.embedding: summary vector for long-term memory (FR-19), HNSW cosine.

GIN / HNSW indexes are PostgreSQL-only (SQLite unit tests cannot build them) and are not
declared on the ORM models.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-13
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.text("CURRENT_TIMESTAMP")
EMBEDDING = Vector(1024).with_variant(sa.JSON(), "sqlite")


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if _is_postgres():
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("start_char", sa.Integer(), nullable=False),
        sa.Column("end_char", sa.Integer(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("embedding_version", sa.String(length=64), nullable=False),
        sa.Column("embedding", EMBEDDING, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint("ordinal >= 0", name=op.f("ck_chunks_ordinal_non_negative")),
        sa.CheckConstraint("page IS NULL OR page >= 1", name=op.f("ck_chunks_page_one_based")),
        sa.CheckConstraint(
            "start_char >= 0 AND end_char > start_char", name=op.f("ck_chunks_span_valid")
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_chunks_source_id_sources"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chunks")),
        sa.UniqueConstraint(
            "source_id", "content_hash", "embedding_version", "ordinal", name="uq_chunks_version"
        ),
    )
    op.create_index("ix_chunks_source_id", "chunks", ["source_id"])

    op.create_table(
        "uploads",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.Column("content_type", sa.String(length=127), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint("size_bytes > 0", name=op.f("ck_uploads_size_positive")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_uploads_user_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_uploads_source_id_sources"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_uploads")),
        sa.UniqueConstraint("source_id", name=op.f("uq_uploads_source_id")),
        sa.UniqueConstraint("object_key", name=op.f("uq_uploads_object_key")),
    )
    op.create_index("ix_uploads_user_id_created_at", "uploads", ["user_id", "created_at"])

    op.create_table(
        "evidence",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_id", sa.Uuid(), nullable=True),
        sa.Column("sub_question_id", sa.String(length=64), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("location", sa.Text(), server_default="", nullable=False),
        sa.Column("claim", sa.Text(), server_default="", nullable=False),
        sa.Column("score", sa.Float(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint("score >= 0 AND score <= 1", name=op.f("ck_evidence_score_range")),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["research_jobs.id"],
            name=op.f("fk_evidence_job_id_research_jobs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name=op.f("fk_evidence_source_id_sources"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id"],
            ["chunks.id"],
            name=op.f("fk_evidence_chunk_id_chunks"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evidence")),
        sa.UniqueConstraint("job_id", "key", name="uq_evidence_job_id_key"),
    )
    op.create_index("ix_evidence_source_id", "evidence", ["source_id"])

    op.create_table(
        "citations",
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("n >= 1", name=op.f("ck_citations_n_positive")),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["reports.id"],
            name="fk_citations_report_id_reports",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["evidence.id"],
            name="fk_citations_evidence_id_evidence",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("report_id", "n", "evidence_id", name="pk_citations"),
    )
    op.create_index("ix_citations_evidence_id", "citations", ["evidence_id"])

    with op.batch_alter_table("reports") as batch:
        batch.add_column(sa.Column("embedding", EMBEDDING, nullable=True))

    if _is_postgres():
        # Hybrid search (app.rag.retriever): the expression must match the query exactly.
        op.execute(
            "CREATE INDEX ix_chunks_text_fts ON chunks USING gin (to_tsvector('simple', text))"
        )
        op.execute(
            "CREATE INDEX ix_chunks_embedding_hnsw ON chunks "
            "USING hnsw (embedding vector_cosine_ops)"
        )
        op.execute(
            "CREATE INDEX ix_reports_embedding_hnsw ON reports "
            "USING hnsw (embedding vector_cosine_ops)"
        )


def downgrade() -> None:
    if _is_postgres():
        op.execute("DROP INDEX IF EXISTS ix_reports_embedding_hnsw")
        op.execute("DROP INDEX IF EXISTS ix_chunks_embedding_hnsw")
        op.execute("DROP INDEX IF EXISTS ix_chunks_text_fts")
    with op.batch_alter_table("reports") as batch:
        batch.drop_column("embedding")
    op.drop_index("ix_citations_evidence_id", table_name="citations")
    op.drop_table("citations")
    op.drop_index("ix_evidence_source_id", table_name="evidence")
    op.drop_table("evidence")
    op.drop_index("ix_uploads_user_id_created_at", table_name="uploads")
    op.drop_table("uploads")
    op.drop_index("ix_chunks_source_id", table_name="chunks")
    op.drop_table("chunks")
