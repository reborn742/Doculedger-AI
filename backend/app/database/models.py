from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class DocumentRecord(Base):
    """Metadata and current processing state for an uploaded document."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(100))
    storage_path: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="uploaded"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    processing_attempts: Mapped[list["ProcessingAttempt"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
    )


class ProcessingAttempt(Base):
    """One processing execution; repeated processing creates a new record."""

    __tablename__ = "processing_attempts"
    __table_args__ = (
        Index("ix_attempt_document_number", "document_id", "attempt_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    extracted_text: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )

    document: Mapped["DocumentRecord"] = relationship(
        back_populates="processing_attempts"
    )
    invoice_record: Mapped["InvoiceRecord | None"] = relationship(
        back_populates="processing_attempt",
        cascade="all, delete-orphan",
        uselist=False,
    )
    embeddings: Mapped[list["DocumentEmbedding"]] = relationship(
        back_populates="processing_attempt",
        cascade="all, delete-orphan",
    )


class InvoiceRecord(Base):
    """Persisted structured invoice result from a processing attempt."""

    __tablename__ = "invoice_records"
    __table_args__ = (
        Index(
            "ix_invoice_duplicate_lookup",
            "supplier_key",
            "invoice_number_key",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    attempt_id: Mapped[int] = mapped_column(
        ForeignKey("processing_attempts.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )

    invoice_number: Mapped[str | None] = mapped_column(String(150))
    invoice_number_key: Mapped[str | None] = mapped_column(String(150))
    invoice_date: Mapped[str | None] = mapped_column(String(32))
    supplier_name: Mapped[str | None] = mapped_column(String(255))
    supplier_key: Mapped[str | None] = mapped_column(String(255))
    customer_name: Mapped[str | None] = mapped_column(String(255))
    subtotal: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    tax: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    total: Mapped[Decimal | None] = mapped_column(Numeric(18, 4))
    currency: Mapped[str | None] = mapped_column(String(10))

    line_items: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    extraction_data: Mapped[dict] = mapped_column(JSON, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    processing_attempt: Mapped["ProcessingAttempt"] = relationship(
        back_populates="invoice_record"
    )
    validation_issues: Mapped[list["ValidationIssueRecord"]] = relationship(
        back_populates="invoice_record",
        cascade="all, delete-orphan",
    )


class ValidationIssueRecord(Base):
    """Persisted validation finding associated with an invoice result."""

    __tablename__ = "validation_issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_record_id: Mapped[int] = mapped_column(
        ForeignKey("invoice_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    field_name: Mapped[str] = mapped_column(String(150), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    requires_review: Mapped[bool] = mapped_column(nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    invoice_record: Mapped["InvoiceRecord"] = relationship(
        back_populates="validation_issues"
    )


class DocumentEmbedding(Base):
    """Local vector representation of one extracted-text chunk."""

    __tablename__ = "document_embeddings"
    __table_args__ = (
        UniqueConstraint(
            "attempt_id",
            "chunk_index",
            name="uq_document_embedding_attempt_chunk",
        ),
        Index("ix_document_embeddings_attempt_id", "attempt_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    attempt_id: Mapped[int] = mapped_column(
        ForeignKey("processing_attempts.id", ondelete="CASCADE"),
        nullable=False,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chunk_text: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list] = mapped_column(JSON, nullable=False)
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    processing_attempt: Mapped["ProcessingAttempt"] = relationship(
        back_populates="embeddings"
    )
