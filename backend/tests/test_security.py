import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.security import SecurityMiddleware, validate_file_signature


def make(**kw):
    app = FastAPI()
    app.add_middleware(SecurityMiddleware, **kw)

    @app.get("/health")
    def h():
        return {"ok": 1}

    @app.get("/api/x")
    def x():
        return {"ok": 1}

    @app.post("/api/up")
    def up():
        return {"ok": 1}

    return TestClient(app)


def test_api_key_required_but_health_open():
    c = make(api_key="secret")
    assert c.get("/health").status_code == 200
    assert c.get("/api/x").status_code == 401
    assert c.get("/api/x", headers={"X-API-Key": "bad"}).status_code == 401
    assert c.get("/api/x", headers={"X-API-Key": "secret"}).status_code == 200


def test_no_key_configured_is_open():
    assert make().get("/api/x").status_code == 200


def test_rate_limit():
    c = make(rate_per_min=3)
    codes = [c.get("/api/x").status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429


def test_body_too_large():
    c = make(max_upload_bytes=10)
    assert c.post("/api/up", content=b"x" * 50).status_code == 413


def test_security_headers():
    r = make().get("/api/x")
    assert r.headers["x-content-type-options"] == "nosniff"


@pytest.fixture(autouse=True)
def strict(monkeypatch):
    monkeypatch.setenv("STRICT_FILE_SIGNATURES", "true")


@pytest.mark.parametrize(
    "name,data",
    [("a.pdf", b"%PDF-1.7"), ("a.png", b"\x89PNG\r\n\x1a\nxx"), ("a.xlsx", b"PK\x03\x04"),
     ("a.csv", b"a,b\n1,2"), ("a.tiff", b"II*\x00")],
)
def test_valid_signatures(name, data):
    validate_file_signature(name, data)


@pytest.mark.parametrize(
    "name,data",
    [("a.pdf", b"MZ\x90\x00"), ("a.png", b"%PDF"), ("a.csv", b"a\x00b"), ("a.xlsx", b"hello")],
)
def test_invalid_signatures(name, data):
    with pytest.raises(ValueError):
        validate_file_signature(name, data)
