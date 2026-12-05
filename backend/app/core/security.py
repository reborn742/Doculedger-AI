"""Security hardening: API-key auth, rate limit, upload limits, headers, CORS.

Environment (all optional; secure defaults noted):
    API_KEY            if set, every /api request needs header X-API-Key
    CORS_ORIGINS       comma list, default http://127.0.0.1:5173,http://localhost:5173
    STRICT_FILE_SIGNATURES default true: file content must match extension
    MAX_UPLOAD_MB      max request body for uploads, default 100
    RATE_LIMIT_PER_MIN max requests per client IP per minute, default 120 (0 = off)
"""

from __future__ import annotations

import hmac
import logging
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

OPEN_PATHS = {"/health", "/docs", "/openapi.json", "/redoc"}
DOC_PATHS = {"/docs", "/openapi.json", "/redoc"}

logger = logging.getLogger(__name__)

SIGNATURES: dict[str, tuple[bytes, ...]] = {
    ".pdf": (b"%PDF",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".tif": (b"II*\x00", b"MM\x00*"),
    ".tiff": (b"II*\x00", b"MM\x00*"),
    ".xlsx": (b"PK\x03\x04",),
    ".xls": (b"\xd0\xcf\x11\xe0",),
}


def validate_file_signature(filename: str, data: bytes) -> None:
    """Raise ValueError if the content does not match the file extension.

    Set STRICT_FILE_SIGNATURES=false to disable (used by legacy tests only).
    """

    if os.getenv("STRICT_FILE_SIGNATURES", "true").lower() in {"0", "false", "no"}:
        return
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext == ".csv":
        if b"\x00" in data[:8192]:
            raise ValueError(f"{filename}: CSV file contains binary data.")
        return
    expected = SIGNATURES.get(ext)
    if expected and not data.startswith(expected):
        raise ValueError(f"{filename}: file content does not match its {ext} extension.")


class SecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, api_key=None, max_upload_bytes=100 * 1024 * 1024, rate_per_min=120):
        super().__init__(app)
        self.api_key = api_key
        self.max_upload_bytes = max_upload_bytes
        self.rate = rate_per_min
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def _rate_limited(self, client: str) -> bool:
        if self.rate <= 0:
            return False
        now = time.monotonic()
        with self.lock:
            q = self.hits[client]
            while q and now - q[0] > 60:
                q.popleft()
            if len(self.hits) > 10_000:
                stale = [k for k, v in self.hits.items() if not v]
                for key in stale:
                    del self.hits[key]
            if len(q) >= self.rate:
                return True
            q.append(now)
            return False

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path in DOC_PATHS and os.getenv("DISABLE_DOCS", "").lower() in {"1", "true", "yes"}:
            return JSONResponse({"detail": "Not found."}, status_code=404)
        if request.method != "OPTIONS" and path not in OPEN_PATHS:
            if self.api_key:
                supplied = request.headers.get("x-api-key", "")
                if not hmac.compare_digest(supplied.encode(), self.api_key.encode()):
                    return JSONResponse({"detail": "Invalid or missing API key."}, status_code=401)
            client = request.client.host if request.client else "unknown"
            if self._rate_limited(client):
                return JSONResponse(
                    {"detail": "Too many requests."}, status_code=429, headers={"Retry-After": "60"}
                )
            length = request.headers.get("content-length")
            if request.method in {"POST", "PUT", "PATCH"}:
                if length is None and request.headers.get("transfer-encoding"):
                    return JSONResponse({"detail": "Content-Length is required."}, status_code=411)
                if length is not None and not length.isdigit():
                    return JSONResponse({"detail": "Invalid Content-Length."}, status_code=400)
                if length and int(length) > self.max_upload_bytes:
                    return JSONResponse({"detail": "Request body too large."}, status_code=413)

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if path not in {"/docs", "/redoc"}:
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'"
            )
        return response


def install_security(app: FastAPI) -> None:
    origins = [
        o.strip()
        for o in os.getenv("CORS_ORIGINS", "http://127.0.0.1:5173,http://localhost:5173").split(",")
        if o.strip()
    ]
    if not os.getenv("API_KEY"):
        logger.warning(
            "API_KEY is not set: the API is open to anyone who can reach it. "
            "Set API_KEY before exposing this service beyond localhost."
        )
    app.add_middleware(
        SecurityMiddleware,
        api_key=os.getenv("API_KEY") or None,
        max_upload_bytes=int(os.getenv("MAX_UPLOAD_MB", "100")) * 1024 * 1024,
        rate_per_min=int(os.getenv("RATE_LIMIT_PER_MIN", "120")),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["X-API-Key", "Content-Type"],
    )
