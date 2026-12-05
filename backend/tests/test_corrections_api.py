"""End-to-end tests for manual corrections (upload -> process -> correct -> verify)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from test_api_integration import create_invoice_pdf, integration_client  # noqa: F401


def upload_and_get_id(client: TestClient) -> int:
    response = client.post(
        "/api/documents/upload",
        files=[("files", ("inv.pdf", create_invoice_pdf(), "application/pdf"))],
    )
    assert response.status_code == 202
    return response.json()["documents"][0]["document_id"]


def results(client: TestClient, document_id: int) -> dict:
    response = client.get(f"/api/documents/{document_id}/results")
    assert response.status_code == 200
    return response.json()


def test_correction_is_saved_and_persisted(integration_client: TestClient) -> None:  # noqa: F811
    document_id = upload_and_get_id(integration_client)

    response = integration_client.patch(
        f"/api/documents/{document_id}/corrections",
        json={"supplier_name": "Corrected Supplier Ltd", "customer_name": "Corrected Customer"},
    )
    assert response.status_code == 200
    assert set(response.json()["corrected_fields"]) == {"supplier_name", "customer_name"}

    # Reloading from the database shows the corrected values.
    invoice = results(integration_client, document_id)["result"]["extraction"]["invoice"]
    assert invoice["supplier_name"] == "Corrected Supplier Ltd"
    assert invoice["customer_name"] == "Corrected Customer"

    # Evidence records who changed it.
    evidence = results(integration_client, document_id)["result"]["extraction"]["evidence"]
    manual = [e for e in evidence if e["extraction_method"] == "manual"]
    assert {e["field_name"] for e in manual} == {"supplier_name", "customer_name"}

    # Search finds the document by its corrected supplier.
    search = integration_client.get("/api/documents/search", params={"supplier": "Corrected Supplier"})
    assert search.status_code == 200
    assert [d["id"] for d in search.json()["documents"]] == [document_id]


def test_amounts_keep_two_decimals(integration_client: TestClient) -> None:  # noqa: F811
    document_id = upload_and_get_id(integration_client)
    response = integration_client.patch(
        f"/api/documents/{document_id}/corrections",
        json={"subtotal": 200.5, "total": 200.5, "tax": 0},
    )
    assert response.status_code == 200
    invoice = response.json()["extraction"]["invoice"]
    assert invoice["subtotal"] == "200.50"
    assert invoice["total"] == "200.50"


def test_inconsistent_correction_needs_review_and_fix_clears_it(
    integration_client: TestClient,  # noqa: F811
) -> None:
    document_id = upload_and_get_id(integration_client)

    bad = integration_client.patch(f"/api/documents/{document_id}/corrections", json={"total": 999})
    assert bad.status_code == 200
    assert bad.json()["status"] == "needs_review"
    assert bad.json()["validation"]["requires_review"] is True
    assert bad.json()["validation"]["issues"]

    fixed = integration_client.patch(f"/api/documents/{document_id}/corrections", json={"total": 200})
    assert fixed.status_code == 200
    assert fixed.json()["status"] == "completed"
    assert fixed.json()["validation"]["issues"] == []
    assert results(integration_client, document_id)["document"]["status"] == "completed"


def test_invalid_correction_is_rejected_and_data_unchanged(
    integration_client: TestClient,  # noqa: F811
) -> None:
    document_id = upload_and_get_id(integration_client)
    before = results(integration_client, document_id)["result"]["extraction"]["invoice"]["total"]

    response = integration_client.patch(
        f"/api/documents/{document_id}/corrections", json={"total": "not a number"}
    )
    assert response.status_code == 422

    after = results(integration_client, document_id)["result"]["extraction"]["invoice"]["total"]
    assert after == before


def test_unknown_field_and_empty_body_are_rejected(integration_client: TestClient) -> None:  # noqa: F811
    document_id = upload_and_get_id(integration_client)
    assert integration_client.patch(
        f"/api/documents/{document_id}/corrections", json={"hacker_field": 1}
    ).status_code == 422
    assert integration_client.patch(f"/api/documents/{document_id}/corrections", json={}).status_code == 400


def test_correction_for_missing_document_returns_404(integration_client: TestClient) -> None:  # noqa: F811
    response = integration_client.patch("/api/documents/999999/corrections", json={"tax": 1})
    assert response.status_code == 404
