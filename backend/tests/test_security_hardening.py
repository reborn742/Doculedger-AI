from fastapi.testclient import TestClient

from app.api.main import app

client = TestClient(app)


def test_security_headers_are_present() -> None:
    response = client.get("/health")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert "camera=()" in response.headers["permissions-policy"]


def test_too_many_files_in_one_request_is_rejected() -> None:
    files = [("files", (f"f{i}.pdf", b"%PDF-1.4", "application/pdf")) for i in range(51)]

    response = client.post("/api/documents/upload", files=files)

    assert response.status_code == 400
    assert "At most" in response.json()["detail"]


def test_overlong_search_query_is_rejected() -> None:
    response = client.get("/api/documents/search", params={"q": "x" * 500})

    assert response.status_code == 400
