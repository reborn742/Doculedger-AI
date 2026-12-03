
from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func
from sqlalchemy.orm import Session, sessionmaker

from app.api import main
from app.database.models import (
    Base,
    DocumentRecord,
    InvoiceRecord,
    ProcessingAttempt,
    ValidationIssueRecord,
)
from app.database.session import build_engine
from app.services.file_storage import LocalFileStorage


@pytest.fixture
def api_client(
    tmp_path,
    monkeypatch,
) -> Generator[TestClient, None, None]:
    database_path = tmp_path / "test_cross_document_api.db"
    test_engine = build_engine(
        f"sqlite:///{database_path.as_posix()}"
    )

    Base.metadata.create_all(bind=test_engine)

    TestSessionLocal = sessionmaker(
        bind=test_engine,
        autoflush=False,
        expire_on_commit=False,
    )

    def override_get_db():
        session = TestSessionLocal()
        try:
            yield session
        finally:
            session.close()

    monkeypatch.setattr(
        main,
        "initialize_database",
        lambda target_engine: None,
    )

    monkeypatch.setattr(
        main,
        "storage",
        LocalFileStorage(tmp_path / "uploads"),
    )

    monkeypatch.setattr(
        main,
        "process_document_background",
        lambda document_id: None,
    )

    main.app.dependency_overrides[main.get_db] = override_get_db

    try:
        with TestClient(main.app) as client:
            yield client
    finally:
        main.app.dependency_overrides.clear()
        test_engine.dispose()


@contextmanager
def database_session() -> Iterator[Session]:
    """Open a session using the isolated database configured by api_client."""

    session_generator = main.app.dependency_overrides[main.get_db]()
    session = next(session_generator)

    try:
        yield session
    finally:
        session_generator.close()


def upload_documents(
    client: TestClient,
    filenames: list[str],
) -> list[int]:
    files = [
        (
            "files",
            (
                filename,
                f"unique test content for {filename}".encode(),
                "application/octet-stream",
            ),
        )
        for filename in filenames
    ]

    response = client.post(
        "/api/documents/upload",
        files=files,
    )

    assert response.status_code == 202

    body = response.json()
    assert body["uploaded_count"] == len(filenames)

    return [
        item["document_id"]
        for item in body["documents"]
    ]


def set_document_status(
    document_id: int,
    status: str,
) -> None:
    with database_session() as session:
        document = session.get(DocumentRecord, document_id)
        assert document is not None

        document.status = status
        session.commit()


def get_document_storage_path(document_id: int) -> str:
    with database_session() as session:
        document = session.get(DocumentRecord, document_id)
        assert document is not None
        assert document.storage_path is not None

        return document.storage_path


def make_invoice(invoice_id: int, total: str = "1150.00"):
    return SimpleNamespace(
        id=invoice_id,
        invoice_number="INV-100",
        invoice_date="2026-12-01",
        supplier_name="ABC Traders",
        customer_name="XYZ Corporation",
        subtotal=Decimal("1000.00"),
        tax=Decimal("150.00"),
        total=Decimal(total),
        currency="BDT",
    )


def prepare_completed_invoice_lookups(
    monkeypatch,
    invoice_records: list,
) -> None:
    attempts = {
        1: SimpleNamespace(id=101, status="completed"),
        2: SimpleNamespace(id=102, status="completed"),
    }

    monkeypatch.setattr(
        main,
        "get_latest_attempt",
        lambda session, document_id: attempts[document_id],
    )

    invoice_iterator = iter(invoice_records)

    def fake_scalars(self, statement, *args, **kwargs):
        return SimpleNamespace(
            first=lambda: next(invoice_iterator)
        )

    monkeypatch.setattr(
        Session,
        "scalars",
        fake_scalars,
    )


def test_pdf_to_pdf_verification_succeeds(
    api_client: TestClient,
    monkeypatch,
) -> None:
    first_id, second_id = upload_documents(
        api_client,
        ["original.pdf", "copy.pdf"],
    )

    prepare_completed_invoice_lookups(
        monkeypatch,
        [
            make_invoice(201),
            make_invoice(202),
        ],
    )

    response = api_client.post(
        "/api/documents/verify",
        json={
            "first_document_id": first_id,
            "second_document_id": second_id,
        },
    )

    assert response.status_code == 200

    body = response.json()

    assert body["identity_match"] is True
    assert body["status"] == "match"
    assert body["requires_review"] is False
    assert body["summary"]["matched_fields"] == 8


def test_pdf_to_spreadsheet_verification_detects_mismatch(
    api_client: TestClient,
    monkeypatch,
) -> None:
    pdf_id, spreadsheet_id = upload_documents(
        api_client,
        ["invoice.pdf", "invoice_register.xlsx"],
    )

    prepare_completed_invoice_lookups(
        monkeypatch,
        [
            make_invoice(201),
            make_invoice(202, total="1200.00"),
        ],
    )

    response = api_client.post(
        "/api/documents/verify",
        json={
            "first_document_id": pdf_id,
            "second_document_id": spreadsheet_id,
        },
    )

    assert response.status_code == 200

    body = response.json()

    assert body["identity_match"] is True
    assert body["status"] == "mismatch"
    assert body["requires_review"] is True
    assert body["mismatches"] == ["total"]


def test_verification_returns_404_for_missing_document(
    api_client: TestClient,
) -> None:
    response = api_client.post(
        "/api/documents/verify",
        json={
            "first_document_id": 999999,
            "second_document_id": 888888,
        },
    )

    assert response.status_code == 404


def test_verification_requires_completed_processing(
    api_client: TestClient,
) -> None:
    first_id, second_id = upload_documents(
        api_client,
        ["first.pdf", "second.pdf"],
    )

    response = api_client.post(
        "/api/documents/verify",
        json={
            "first_document_id": first_id,
            "second_document_id": second_id,
        },
    )

    assert response.status_code == 409


def test_verification_rejects_same_document(
    api_client: TestClient,
) -> None:
    document_id = upload_documents(
        api_client,
        ["invoice.pdf"],
    )[0]

    response = api_client.post(
        "/api/documents/verify",
        json={
            "first_document_id": document_id,
            "second_document_id": document_id,
        },
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "status",
    ["queued", "processing"],
)
def test_delete_rejects_document_while_processing(
    api_client: TestClient,
    status: str,
) -> None:
    document_id = upload_documents(
        api_client,
        [f"{status}.pdf"],
    )[0]

    set_document_status(document_id, status)
    storage_path = get_document_storage_path(document_id)

    response = api_client.delete(
        f"/api/documents/{document_id}"
    )

    assert response.status_code == 409

    with database_session() as session:
        assert session.get(DocumentRecord, document_id) is not None

    assert Path(storage_path).is_file()


def test_delete_returns_404_for_missing_document(
    api_client: TestClient,
) -> None:
    response = api_client.delete(
        "/api/documents/999999"
    )

    assert response.status_code == 404


def test_delete_removes_document_file_and_related_records(
    api_client: TestClient,
) -> None:
    document_id = upload_documents(
        api_client,
        ["completed_invoice.pdf"],
    )[0]

    set_document_status(document_id, "completed")
    storage_path = get_document_storage_path(document_id)

    assert Path(storage_path).is_file()

    with database_session() as session:
        document = session.get(DocumentRecord, document_id)
        assert document is not None

        attempt = ProcessingAttempt(
            document_id=document_id,
            attempt_number=1,
            status="completed",
        )
        session.add(attempt)
        session.flush()

        invoice = InvoiceRecord(
            document_id=document_id,
            attempt_id=attempt.id,
            extraction_data={},
        )
        session.add(invoice)
        session.flush()

        validation_issue = ValidationIssueRecord(
            invoice_record_id=invoice.id,
            code="TEST_ISSUE",
            severity="warning",
            field_name="total",
            message="Test validation issue.",
            requires_review=True,
        )
        session.add(validation_issue)
        session.commit()

    response = api_client.delete(
        f"/api/documents/{document_id}"
    )

    assert response.status_code == 200

    body = response.json()

    assert body["document_id"] == document_id
    assert body["status"] == "deleted"
    assert body["file_deleted"] is True
    assert body["warning"] is None

    assert not Path(storage_path).exists()

    with database_session() as session:
        assert session.get(DocumentRecord, document_id) is None

        assert (
            session.query(ProcessingAttempt)
            .filter(ProcessingAttempt.document_id == document_id)
            .count()
            == 0
        )

        assert (
            session.query(InvoiceRecord)
            .filter(InvoiceRecord.document_id == document_id)
            .count()
            == 0
        )

        assert (
            session.query(ValidationIssueRecord)
            .count()
            == 0
        )


def test_delete_reports_storage_failure_after_database_deletion(
    api_client: TestClient,
    monkeypatch,
) -> None:
    document_id = upload_documents(
        api_client,
        ["storage_failure.pdf"],
    )[0]

    set_document_status(document_id, "completed")
    storage_path = get_document_storage_path(document_id)

    def fail_delete(path: str) -> None:
        raise OSError("Simulated storage failure.")

    monkeypatch.setattr(
        main.storage,
        "delete",
        fail_delete,
    )

    response = api_client.delete(
        f"/api/documents/{document_id}"
    )

    assert response.status_code == 200

    body = response.json()

    assert body["document_id"] == document_id
    assert body["status"] == "deleted"
    assert body["file_deleted"] is False
    assert "Simulated storage failure." in body["warning"]

    with database_session() as session:
        assert session.get(DocumentRecord, document_id) is None

    assert Path(storage_path).is_file()
