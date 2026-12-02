
from __future__ import annotations

from collections.abc import Generator
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.api import main
from app.database.models import Base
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
