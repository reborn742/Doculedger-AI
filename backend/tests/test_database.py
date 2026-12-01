
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.models import (
    Base,
    DocumentRecord,
    InvoiceRecord,
    ProcessingAttempt,
    ValidationIssueRecord,
)
from app.database.repository import DocumentRepository
from app.extraction.invoice_models import (
    InvoiceData,
    InvoiceExtractionResult,
    InvoiceLineItem,
)
from app.validation.invoice_validator import InvoiceValidator


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    Base.metadata.create_all(engine)

    Session = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )

    with Session() as db_session:
        yield db_session

    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def repository():
    return DocumentRepository()


def make_extraction(
    filename="invoice.pdf",
    invoice_number="INV-001",
    supplier="ABC Traders",
):
    invoice = InvoiceData(
        invoice_number=invoice_number,
        invoice_date="2026-12-01",
        supplier_name=supplier,
        customer_name="XYZ Corporation",
        subtotal=Decimal("1000.00"),
        tax=Decimal("150.00"),
        total=Decimal("1150.00"),
        currency="BDT",
        line_items=[
            InvoiceLineItem(
                description="Paper A4",
                quantity=Decimal("10"),
                unit_price=Decimal("100.00"),
                amount=Decimal("1000.00"),
            )
        ],
    )

    return InvoiceExtractionResult(
        source_filename=filename,
        invoice=invoice,
    )


def register_document(session, repository, filename, content):
    file_hash = repository.calculate_sha256(content)

    return repository.create_document(
        session=session,
        filename=filename,
        file_sha256=file_hash,
        file_size=len(content),
        mime_type="application/pdf",
    )


def persist_invoice(
    session,
    repository,
    filename,
    content,
    invoice_number="INV-001",
    supplier="ABC Traders",
):
    document = register_document(
        session,
        repository,
        filename,
        content,
    )

    attempt = repository.start_processing_attempt(
        session,
        document.id,
    )

    extraction = make_extraction(
        filename=filename,
        invoice_number=invoice_number,
        supplier=supplier,
    )

    validation = InvoiceValidator().validate(extraction)

    record = repository.complete_processing_attempt(
        session,
        attempt.id,
        extraction,
        validation,
        extracted_text="Invoice Number: " + invoice_number,
    )

    session.flush()

    return document, attempt, record


def test_calculate_sha256(repository):
    first = repository.calculate_sha256(b"invoice content")
    second = repository.calculate_sha256(b"invoice content")
    different = repository.calculate_sha256(b"different content")

    assert len(first) == 64
    assert first == second
    assert first != different


def test_create_document(session, repository):
    document = register_document(
        session,
        repository,
        "invoice.pdf",
        b"invoice content",
    )

    assert document.id is not None
    assert document.filename == "invoice.pdf"
    assert document.file_size == len(b"invoice content")
    assert document.status == "uploaded"
    assert document.mime_type == "application/pdf"


def test_document_rejects_invalid_hash(session, repository):
    with pytest.raises(ValueError):
        repository.create_document(
            session,
            "invoice.pdf",
            "invalid-hash",
            100,
        )


def test_document_rejects_negative_size(session, repository):
    with pytest.raises(ValueError):
        repository.create_document(
            session,
            "invoice.pdf",
            "a" * 64,
            -1,
        )


def test_document_rejects_empty_filename(session, repository):
    with pytest.raises(ValueError):
        repository.create_document(
            session,
            "   ",
            "a" * 64,
            100,
        )


def test_duplicate_file_detection(session, repository):
    first = register_document(
        session,
        repository,
        "first.pdf",
        b"same file content",
    )

    second = register_document(
        session,
        repository,
        "renamed-copy.pdf",
        b"same file content",
    )

    duplicates = repository.find_duplicate_files(
        session,
        first.file_sha256,
    )

    assert len(duplicates) == 2
    assert {item.id for item in duplicates} == {
        first.id,
        second.id,
    }


def test_duplicate_file_search_can_exclude_document(
    session,
    repository,
):
    first = register_document(
        session,
        repository,
        "first.pdf",
        b"same file content",
    )

    second = register_document(
        session,
        repository,
        "second.pdf",
        b"same file content",
    )

    duplicates = repository.find_duplicate_files(
        session,
        first.file_sha256,
        exclude_document_id=first.id,
    )

    assert len(duplicates) == 1
    assert duplicates[0].id == second.id


def test_processing_attempt_numbers_increase(
    session,
    repository,
):
    document = register_document(
        session,
        repository,
        "invoice.pdf",
        b"invoice content",
    )

    first = repository.start_processing_attempt(
        session,
        document.id,
    )

    repository.fail_processing_attempt(
        session,
        first.id,
        "Temporary processing failure",
    )

    second = repository.start_processing_attempt(
        session,
        document.id,
    )

    assert first.attempt_number == 1
    assert second.attempt_number == 2
    assert second.status == "processing"
    assert document.status == "processing"


def test_processing_attempt_rejects_unknown_document(
    session,
    repository,
):
    with pytest.raises(ValueError):
        repository.start_processing_attempt(session, 9999)


def test_complete_attempt_persists_invoice_and_text(
    session,
    repository,
):
    document = register_document(
        session,
        repository,
        "invoice.pdf",
        b"invoice content",
    )

    attempt = repository.start_processing_attempt(
        session,
        document.id,
    )

    extraction = make_extraction()
    validation = InvoiceValidator().validate(extraction)

    record = repository.complete_processing_attempt(
        session,
        attempt.id,
        extraction,
        validation,
        extracted_text="Extracted invoice text",
    )

    assert record.id is not None
    assert record.document_id == document.id
    assert record.invoice_number == "INV-001"
    assert record.supplier_name == "ABC Traders"
    assert record.subtotal == Decimal("1000.0000")
    assert record.total == Decimal("1150.0000")
    assert len(record.line_items) == 1
    assert record.extraction_data["invoice"]["invoice_number"] == "INV-001"

    assert attempt.status == "completed"
    assert attempt.extracted_text == "Extracted invoice text"
    assert attempt.completed_at is not None
    assert document.status == "completed"


def test_validation_issues_are_persisted(
    session,
    repository,
):
    document = register_document(
        session,
        repository,
        "partial.pdf",
        b"partial invoice",
    )

    attempt = repository.start_processing_attempt(
        session,
        document.id,
    )

    extraction = InvoiceExtractionResult(
        source_filename="partial.pdf",
        invoice=InvoiceData(
            invoice_number="INV-002",
            total=Decimal("500.00"),
        ),
    )

    validation = InvoiceValidator().validate(extraction)

    record = repository.complete_processing_attempt(
        session,
        attempt.id,
        extraction,
        validation,
    )

    issues = session.scalars(
        select(ValidationIssueRecord).where(
            ValidationIssueRecord.invoice_record_id == record.id
        )
    ).all()

    assert len(issues) > 0
    assert any(
        issue.code == "missing_required_field"
        for issue in issues
    )
    assert document.status == "needs_review"


def test_failed_attempt_persists_error(
    session,
    repository,
):
    document = register_document(
        session,
        repository,
        "broken.pdf",
        b"broken document",
    )

    attempt = repository.start_processing_attempt(
        session,
        document.id,
    )

    repository.fail_processing_attempt(
        session,
        attempt.id,
        "Unable to process document",
    )

    assert attempt.status == "failed"
    assert attempt.error_message == "Unable to process document"
    assert attempt.completed_at is not None
    assert document.status == "failed"


def test_duplicate_invoice_detection(
    session,
    repository,
):
    _, _, first = persist_invoice(
        session,
        repository,
        "first.pdf",
        b"first file",
        invoice_number="INV-100",
        supplier="ABC Traders",
    )

    _, _, second = persist_invoice(
        session,
        repository,
        "second.pdf",
        b"second file",
        invoice_number="inv-100",
        supplier="abc traders",
    )

    duplicates = repository.find_duplicate_invoices(
        session,
        second.id,
    )

    assert len(duplicates) == 1
    assert duplicates[0].id == first.id


def test_different_supplier_is_not_duplicate(
    session,
    repository,
):
    _, _, first = persist_invoice(
        session,
        repository,
        "first.pdf",
        b"first file",
        invoice_number="INV-200",
        supplier="ABC Traders",
    )

    _, _, second = persist_invoice(
        session,
        repository,
        "second.pdf",
        b"second file",
        invoice_number="INV-200",
        supplier="XYZ Traders",
    )

    duplicates = repository.find_duplicate_invoices(
        session,
        second.id,
    )

    assert all(item.id != first.id for item in duplicates)
    assert duplicates == []


def test_missing_invoice_identifiers_are_not_duplicates(
    session,
    repository,
):
    document = register_document(
        session,
        repository,
        "incomplete.pdf",
        b"incomplete file",
    )

    attempt = repository.start_processing_attempt(
        session,
        document.id,
    )

    extraction = InvoiceExtractionResult(
        source_filename="incomplete.pdf",
        invoice=InvoiceData(
            supplier_name="ABC Traders",
        ),
    )

    validation = InvoiceValidator().validate(extraction)

    record = repository.complete_processing_attempt(
        session,
        attempt.id,
        extraction,
        validation,
    )

    assert repository.find_duplicate_invoices(
        session,
        record.id,
    ) == []


def test_completed_attempt_cannot_be_completed_twice(
    session,
    repository,
):
    document = register_document(
        session,
        repository,
        "invoice.pdf",
        b"invoice content",
    )

    attempt = repository.start_processing_attempt(
        session,
        document.id,
    )

    extraction = make_extraction()
    validation = InvoiceValidator().validate(extraction)

    repository.complete_processing_attempt(
        session,
        attempt.id,
        extraction,
        validation,
    )

    with pytest.raises(ValueError):
        repository.complete_processing_attempt(
            session,
            attempt.id,
            extraction,
            validation,
        )


def test_extraction_filename_must_match_document(
    session,
    repository,
):
    document = register_document(
        session,
        repository,
        "invoice.pdf",
        b"invoice content",
    )

    attempt = repository.start_processing_attempt(
        session,
        document.id,
    )

    extraction = make_extraction(filename="different.pdf")
    validation = InvoiceValidator().validate(extraction)

    with pytest.raises(ValueError):
        repository.complete_processing_attempt(
            session,
            attempt.id,
            extraction,
            validation,
        )


def test_processing_history_is_preserved(
    session,
    repository,
):
    document = register_document(
        session,
        repository,
        "invoice.pdf",
        b"invoice content",
    )

    first = repository.start_processing_attempt(
        session,
        document.id,
    )

    repository.fail_processing_attempt(
        session,
        first.id,
        "First attempt failed",
    )

    second = repository.start_processing_attempt(
        session,
        document.id,
    )

    attempts = session.scalars(
        select(ProcessingAttempt).where(
            ProcessingAttempt.document_id == document.id
        ).order_by(ProcessingAttempt.attempt_number)
    ).all()

    assert len(attempts) == 2
    assert attempts[0].status == "failed"
    assert attempts[1].status == "processing"
