
from __future__ import annotations

from collections.abc import Generator

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.api import main
from app.database.models import Base
from app.database.session import build_engine
from app.services.file_storage import LocalFileStorage


def create_invoice_pdf() -> bytes:
    """Create a digital invoice PDF with fields the extractor recognizes."""

    document = pymupdf.open()
    page = document.new_page()

    invoice_text = "\n".join(
        [
            "INVOICE",
            "Invoice Number: INV-2026-004",
            "Invoice Date: 2026-11-30",
            "Supplier: Acme Supplies Ltd",
            "Customer: Example Customer",
            "Widget A 2 100.00 200.00",
            "Subtotal: BDT 200.00",
            "Tax: BDT 0.00",
            "Total: BDT 200.00",
        ]
    )

    page.insert_textbox(
        pymupdf.Rect(50, 50, 550, 750),
        invoice_text,
        fontsize=12,
    )

    pdf_bytes = document.tobytes()
    document.close()

    return pdf_bytes


@pytest.fixture
def integration_client(
    tmp_path,
    monkeypatch,
) -> Generator[TestClient, None, None]:
    """Run the real background processor against isolated resources."""

    database_path = tmp_path / "integration.db"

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

    # The background worker uses this session factory directly.
    monkeypatch.setattr(
        main,
        "SessionLocal",
        TestSessionLocal,
    )

    # Upload and background processing share isolated storage.
    monkeypatch.setattr(
        main,
        "storage",
        LocalFileStorage(tmp_path / "uploads"),
    )

    # Deliberately do not mock process_document_background.
    main.app.dependency_overrides[main.get_db] = override_get_db

    try:
        with TestClient(main.app) as client:
            yield client
    finally:
        main.app.dependency_overrides.clear()
        test_engine.dispose()


def test_real_upload_background_processing_and_results(
    integration_client: TestClient,
) -> None:
    """Verify upload through extraction, validation and result retrieval."""

    pdf_bytes = create_invoice_pdf()

    upload_response = integration_client.post(
        "/api/documents/upload",
        files=[
            (
                "files",
                (
                    "integration_invoice.pdf",
                    pdf_bytes,
                    "application/pdf",
                ),
            )
        ],
    )

    assert upload_response.status_code == 202

    upload_body = upload_response.json()

    assert upload_body["uploaded_count"] == 1
    assert upload_body["rejected_or_duplicate_count"] == 0

    document = upload_body["documents"][0]
    document_id = document["document_id"]

    assert document_id is not None

    # TestClient executes FastAPI background tasks before returning
    # the response, so the real worker should have finished here.
    status_response = integration_client.get(
        f"/api/documents/{document_id}/status"
    )

    assert status_response.status_code == 200

    status_body = status_response.json()

    assert status_body["id"] == document_id
    assert status_body["status"] in {"completed", "needs_review"}
    assert status_body["latest_attempt"] is not None

    results_response = integration_client.get(
        f"/api/documents/{document_id}/results"
    )

    assert results_response.status_code == 200

    results_body = results_response.json()

    assert results_body["document"]["id"] == document_id
    assert results_body["result"] is not None

    # Confirm that extracted invoice data and source text reached
    # the results API. The endpoint's JSON structure may evolve,
    # so inspect the serialized response rather than assuming
    # undocumented nested field names.
    serialized_results = results_response.text

    assert "INV-2026-004" in serialized_results
    assert "Acme Supplies Ltd" in serialized_results
    assert "Example Customer" in serialized_results
    assert "200.00" in serialized_results
