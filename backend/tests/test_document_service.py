
from __future__ import annotations

import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database.models import (
    Base,
    DocumentRecord,
    InvoiceRecord,
    ProcessingAttempt,
)
from app.processors.document_processor import (
    DocumentProcessingResult,
    PageResult,
)
from app.processors.spreadsheet_processor import SpreadsheetProcessor
from app.services.document_service import DocumentService


INVOICE_TEXT = """\
Invoice Number: INV-2026-001
Invoice Date: 2026-12-01
Supplier: ABC Traders
Customer: XYZ Corporation
Paper A4 10 100.00 1000.00
Subtotal: BDT 1,000.00
VAT: BDT 150.00
Grand Total: BDT 1,150.00
"""


class SuccessfulDocumentProcessor:
    def process(self, file_path):
        assert file_path.exists()

        return DocumentProcessingResult(
            filename=file_path.name,
            document_type="pdf",
            success=True,
            pages=[
                PageResult(
                    page_number=1,
                    text=INVOICE_TEXT,
                    extraction_method="digital_text",
                )
            ],
        )


class FailedDocumentProcessor:
    def process(self, file_path):
        return DocumentProcessingResult(
            filename=file_path.name,
            document_type="pdf",
            success=False,
            errors=["Unable to extract document content."],
        )


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(engine)

    with Session(engine) as database_session:
        yield database_session

    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def service():
    return DocumentService(
        document_processor=SuccessfulDocumentProcessor(),
        spreadsheet_processor=SpreadsheetProcessor(),
    )


def test_successful_upload_persists_invoice(session, service):
    result = service.upload(
        session=session,
        filename="invoice.pdf",
        file_bytes=b"sample-pdf-content",
        mime_type="application/pdf",
    )

    assert result.status == "completed"
    assert result.document_id is not None
    assert result.attempt_id is not None
    assert result.invoice_record_id is not None

    invoice = session.get(InvoiceRecord, result.invoice_record_id)

    assert invoice is not None
    assert invoice.invoice_number == "INV-2026-001"
    assert invoice.supplier_name == "ABC Traders"
    assert str(invoice.total) == "1150.0000"

    attempt = session.get(ProcessingAttempt, result.attempt_id)

    assert attempt.status == "completed"
    assert INVOICE_TEXT in attempt.extracted_text


def test_identical_upload_is_detected(session, service):
    first = service.upload(
        session,
        "invoice.pdf",
        b"same-file-content",
    )

    second = service.upload(
        session,
        "another-name.pdf",
        b"same-file-content",
    )

    assert first.status == "completed"
    assert second.status == "duplicate_file"
    assert second.duplicate_document_id == first.document_id

    documents = session.scalars(
        select(DocumentRecord)
    ).all()

    attempts = session.scalars(
        select(ProcessingAttempt)
    ).all()

    assert len(documents) == 1
    assert len(attempts) == 1


def test_failed_processing_is_recorded(session):
    failing_service = DocumentService(
        document_processor=FailedDocumentProcessor(),
        spreadsheet_processor=SpreadsheetProcessor(),
    )

    result = failing_service.upload(
        session,
        "broken.pdf",
        b"some-file-content",
    )

    assert result.status == "failed"
    assert result.errors

    document = session.get(DocumentRecord, result.document_id)
    attempt = session.get(ProcessingAttempt, result.attempt_id)

    assert document.status == "failed"
    assert attempt.status == "failed"
    assert attempt.error_message


def test_reprocessing_creates_new_attempt(session, service):
    first = service.upload(
        session,
        "invoice.pdf",
        b"original-file-content",
    )

    second = service.reprocess(
        session,
        document_id=first.document_id,
        file_bytes=b"original-file-content",
    )

    assert second.status == "completed"
    assert second.document_id == first.document_id
    assert second.attempt_number == 2

    attempts = session.scalars(
        select(ProcessingAttempt).where(
            ProcessingAttempt.document_id == first.document_id
        )
    ).all()

    invoices = session.scalars(
        select(InvoiceRecord).where(
            InvoiceRecord.document_id == first.document_id
        )
    ).all()

    assert len(attempts) == 2
    assert len(invoices) == 2
    assert [attempt.attempt_number for attempt in attempts] == [1, 2]


def test_reprocessing_rejects_different_file(session, service):
    first = service.upload(
        session,
        "invoice.pdf",
        b"original-file-content",
    )

    with pytest.raises(ValueError, match="does not match"):
        service.reprocess(
            session,
            document_id=first.document_id,
            file_bytes=b"different-file-content",
        )


def test_reprocessing_unknown_document_fails(session, service):
    with pytest.raises(ValueError, match="does not exist"):
        service.reprocess(
            session,
            document_id=999,
            file_bytes=b"some-content",
        )


def test_upload_rejects_unsupported_format(session, service):
    with pytest.raises(ValueError, match="Unsupported file format"):
        service.upload(
            session,
            "document.docx",
            b"some-content",
        )


def test_upload_rejects_empty_file(session, service):
    with pytest.raises(ValueError, match="empty"):
        service.upload(
            session,
            "invoice.pdf",
            b"",
        )


def test_upload_sanitizes_filename(session, service):
    result = service.upload(
        session,
        r"C:\Users\Faisal\Documents\invoice.pdf",
        b"sample-content",
    )

    document = session.get(DocumentRecord, result.document_id)

    assert document.filename == "invoice.pdf"


def test_spreadsheet_upload_preserves_structured_content(session):
    spreadsheet_service = DocumentService(
        document_processor=SuccessfulDocumentProcessor(),
        spreadsheet_processor=SpreadsheetProcessor(),
    )

    csv_content = (
        "Invoice Number,Invoice Date,Supplier,Customer,"
        "Subtotal,VAT,Grand Total,Currency\n"
        "INV-CSV-001,2026-12-01,ABC Traders,XYZ Corporation,"
        "1000,150,1150,BDT\n"
    ).encode("utf-8")

    result = spreadsheet_service.upload(
        session,
        "invoice.csv",
        csv_content,
        mime_type="text/csv",
    )

    assert result.document_id is not None
    assert result.processing_result["success"] is True
    assert result.processing_result["total_rows"] == 1

    attempt = session.get(ProcessingAttempt, result.attempt_id)

    assert '"sheet_name": "CSV"' in attempt.extracted_text
    assert '"INV-CSV-001"' in attempt.extracted_text

    invoice = session.get(InvoiceRecord, result.invoice_record_id)

    assert invoice.invoice_number == "INV-CSV-001"
    assert invoice.supplier_name == "ABC Traders"
    assert invoice.currency == "BDT"
