from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin, VectorType

if TYPE_CHECKING:
    from app.models.source import Source


class Chunk(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """An ~800-token slice of a source, with its embedding (S3-RU-1/2/3).

    Chunks of public sources are shared across users (a paper is indexed once). Uploaded
    PDFs are private: their source is owned through ``uploads``, and the retriever only
    sees them via that link.

    ``start_char`` / ``end_char`` are half-open offsets into the page text (PDF) or the
    whole document (HTML, ``page`` NULL), so a quote can be traced back exactly.

    PostgreSQL-only indexes live in migration 0003 (not declared here because SQLite unit
    tests cannot build them): GIN on ``to_tsvector('simple', text)`` and HNSW on
    ``embedding vector_cosine_ops``.
    """

    __tablename__ = "chunks"
    __table_args__ = (
        # Retries / re-indexing of the same content and model never duplicate chunks.
        UniqueConstraint(
            "source_id", "content_hash", "embedding_version", "ordinal", name="uq_chunks_version"
        ),
        CheckConstraint("ordinal >= 0", name="ordinal_non_negative"),
        CheckConstraint("page IS NULL OR page >= 1", name="page_one_based"),
        CheckConstraint("start_char >= 0 AND end_char > start_char", name="span_valid"),
        Index("ix_chunks_source_id", "source_id"),
    )

    source_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sources.id", ondelete="CASCADE"))
    ordinal: Mapped[int] = mapped_column(Integer)
    page: Mapped[int | None] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    start_char: Mapped[int] = mapped_column(Integer)
    end_char: Mapped[int] = mapped_column(Integer)
    token_count: Mapped[int] = mapped_column(Integer)
    # sha256 of the source content this chunk was cut from.
    content_hash: Mapped[str] = mapped_column(String(64))
    # Embedding model + version, e.g. "bge-m3@ollama"; vectors of different models never mix.
    embedding_version: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[list[float] | None] = mapped_column(VectorType)

    source: Mapped[Source] = relationship()
