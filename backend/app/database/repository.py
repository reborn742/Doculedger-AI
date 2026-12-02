
from __future__ import annotations

import re
from datetime import timezone
from hashlib import sha256

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models import (
    DocumentRecord,
    InvoiceRecord,
    ProcessingAttempt,
    ValidationIssueRecord,
)
from app.extraction.invoice_models import InvoiceExtractionResult
from app.validation.invoice_validator import InvoiceValidationResult


class DocumentRepository:
    """Database operations for documents, processing, and invoice results."""

    @staticmethod
    def calculate_sha256(file_bytes: bytes) -> str:
        """Calculate a SHA-256 hash for file contents."""

        if not isinstance(file_bytes, bytes):
            raise TypeError("File contents must be bytes.")

        return sha256(file_bytes).hexdigest()

    @staticmethod
    def normalize_supplier(value: str | None) -> str | None:
        """Normalize supplier names for conservative duplicate matching."""

        if not value or not value.strip():
            return None

        normalized = re.sub(
            r"[^a-z0-9]+",
            " ",
            value.casefold(),
        ).strip()

        return normalized or None

    @staticmethod
    def normalize_invoice_number(value: str | None) -> str | None:
        """Normalize invoice numbers by ignoring case and whitespace."""

        if not value or not value.strip():
            return None

        return re.sub(r"\s+", "", value).casefold() or None

    def create_document(
        self,
        session: Session,
        filename: str,
        file_sha256: str,
        file_size: int,
        mime_type: str | None = None,
        storage_path: str | None = None,
    ) -> DocumentRecord:
        """Register an uploaded document."""

        if not filename or not filename.strip():
            raise ValueError("Filename must not be empty.")

        if not re.fullmatch(r"[a-fA-F0-9]{64}", file_sha256 or ""):
            raise ValueError("A valid 64-character SHA-256 hash is required.")

        if not isinstance(file_size, int) or isinstance(file_size, bool):
            raise TypeError("File size must be an integer.")

        if file_size < 0:
            raise ValueError("File size cannot be negative.")

        document = DocumentRecord(
            filename=filename.strip(),
            file_sha256=file_sha256.lower(),
            file_size=file_size,
            mime_type=mime_type,
            storage_path=storage_path,
            status="uploaded",
        )

        session.add(document)
        session.flush()

        return document

    def find_duplicate_files(
        self,
        session: Session,
        file_sha256: str,
        exclude_document_id: int | None = None,
    ) -> list[DocumentRecord]:
        """Find other documents with identical file contents."""

        statement = select(DocumentRecord).where(
            DocumentRecord.file_sha256 == file_sha256.lower()
        )

        if exclude_document_id is not None:
            statement = statement.where(
                DocumentRecord.id != exclude_document_id
            )

        return list(session.scalars(statement).all())

    def start_processing_attempt(
        self,
        session: Session,
        document_id: int,
    ) -> ProcessingAttempt:
        """Start a new processing attempt without deleting prior attempts."""

        document = session.get(DocumentRecord, document_id)

        if document is None:
            raise ValueError("Document does not exist.")

        previous_count = session.scalar(
            select(func.max(ProcessingAttempt.attempt_number)).where(
                ProcessingAttempt.document_id == document_id
            )
        )

        attempt = ProcessingAttempt(
            document_id=document_id,
            attempt_number=(previous_count or 0) + 1,
            status="processing",
        )

        document.status = "processing"
        session.add(attempt)
        session.flush()

        return attempt

    def complete_processing_attempt(
        self,
        session: Session,
        attempt_id: int,
        extraction: InvoiceExtractionResult,
        validation: InvoiceValidationResult,
        extracted_text: str | None = None,
    ) -> InvoiceRecord:
        """Persist extraction and validation results for an attempt."""

        attempt = session.get(ProcessingAttempt, attempt_id)

        if attempt is None:
            raise ValueError("Processing attempt does not exist.")

        if attempt.status != "processing":
            raise ValueError(
                "Only an active processing attempt can be completed."
            )

        if extraction.source_filename != attempt.document.filename:
            raise ValueError(
                "Extraction filename does not match the registered document."
            )

        if validation.source_filename != extraction.source_filename:
            raise ValueError(
                "Validation filename does not match the extraction result."
            )

        invoice = extraction.invoice

        invoice_record = InvoiceRecord(
            document_id=attempt.document_id,
            attempt_id=attempt.id,
            invoice_number=invoice.invoice_number,
            invoice_number_key=self.normalize_invoice_number(
                invoice.invoice_number
            ),
            invoice_date=invoice.invoice_date,
            supplier_name=invoice.supplier_name,
            supplier_key=self.normalize_supplier(invoice.supplier_name),
            customer_name=invoice.customer_name,
            subtotal=invoice.subtotal,
            tax=invoice.tax,
            total=invoice.total,
            currency=invoice.currency,
            line_items=[
                item.model_dump(mode="json")
                for item in invoice.line_items
            ],
            extraction_data=extraction.to_dict(),
        )

        for issue in validation.issues:
            invoice_record.validation_issues.append(
                ValidationIssueRecord(
                    code=issue.code,
                    severity=issue.severity,
                    field_name=issue.field_name,
                    message=issue.message,
                    requires_review=issue.requires_review,
                )
            )

        attempt.extracted_text = extracted_text
        attempt.status = "completed"
        attempt.completed_at = self._utc_now()

        document = attempt.document
        document.status = (
            "needs_review" if validation.requires_review else "completed"
        )

        session.add(invoice_record)
        session.flush()

        return invoice_record

    def fail_processing_attempt(
        self,
        session: Session,
        attempt_id: int,
        error_message: str,
    ) -> ProcessingAttempt:
        """Record a failed attempt while retaining its history."""

        attempt = session.get(ProcessingAttempt, attempt_id)

        if attempt is None:
            raise ValueError("Processing attempt does not exist.")

        if attempt.status != "processing":
            raise ValueError(
                "Only an active processing attempt can be marked failed."
            )

        if not error_message or not error_message.strip():
            raise ValueError("An error message is required.")

        attempt.status = "failed"
        attempt.error_message = error_message.strip()
        attempt.completed_at = self._utc_now()
        attempt.document.status = "failed"

        session.flush()

        return attempt

    def find_duplicate_invoices(
        self,
        session: Session,
        invoice_record_id: int,
    ) -> list[InvoiceRecord]:
        """
        Find records with the same normalized supplier and invoice number.
        Missing identifiers are not treated as matches.
        """

        target = session.get(InvoiceRecord, invoice_record_id)

        if target is None:
            raise ValueError("Invoice record does not exist.")

        if not target.supplier_key or not target.invoice_number_key:
            return []

        statement = select(InvoiceRecord).where(
            InvoiceRecord.id != target.id,
            InvoiceRecord.supplier_key == target.supplier_key,
            InvoiceRecord.invoice_number_key == target.invoice_number_key,
        )

        return list(session.scalars(statement).all())

    @staticmethod
    def _utc_now():
        from datetime import datetime

        return datetime.now(timezone.utc)
