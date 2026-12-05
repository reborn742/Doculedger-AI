# Security

## Controls in place

| Area | Control |
|---|---|
| Authentication | Optional shared API key (`API_KEY`), checked with a constant-time comparison on every `/api` request. The frontend dev proxy adds it server-side, so it is not in the browser bundle. |
| Abuse protection | Per-IP rate limit (`RATE_LIMIT_PER_MIN`, default 120), request-size cap, `Content-Length` required for chunked bodies. |
| Upload hygiene | Extension allow-list, content-signature check (a file must be what its extension says), stored under a random name, original name sanitized (no paths, control characters or huge names), path-traversal guard on read/delete. |
| Resource limits | Per-file size (`MAX_FILE_MB`), files per request, PDF pages, TIFF frames, image pixels (decompression-bomb guard), worksheets per workbook, .xlsx zip-bomb check, search query length. All are environment variables (see `app/core/limits.py`). |
| Spreadsheet parsing | `defusedxml` is installed so XML bombs in workbooks are rejected. |
| Transport headers | `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Cache-Control: no-store`, `Permissions-Policy`, and a locked-down `Content-Security-Policy` on API responses. |
| CORS | Allow-list of origins (`CORS_ORIGINS`), no credentials, limited methods and headers. |
| API docs | Can be switched off with `DISABLE_DOCS=true`. |
| Data access | SQLAlchemy ORM only (parameterized queries). |
| LLM safety | Optional Gemini call: the key travels in a header, never in the URL or logs; every returned value must appear in the source text, which also blunts prompt-injection attempts inside documents; failures fall back to rules. |
| Secrets | Keys come from environment variables; `.env*` is git-ignored. |
| Dependencies | `npm audit` reports 0 vulnerabilities. For Python run `pip install pip-audit` then `pip-audit -r backend/requirements.txt`. |

## Recommended deployment settings

```powershell
$env:API_KEY = "<long random value>"
$env:DISABLE_DOCS = "true"
$env:CORS_ORIGINS = "https://your-frontend.example"
```

Run behind a TLS-terminating reverse proxy (HTTPS); the app itself serves plain HTTP.

## Known limitations (not fixed, by design of a prototype)

1. One shared API key, not per-user accounts or roles.
2. No malware scanning of uploads (a production system would add ClamAV or similar).
3. Uploaded files and the SQLite database are stored unencrypted on disk.
4. The rate limiter keeps its counters in process memory, so it resets on restart and is per instance.
5. With `GEMINI_API_KEY` set, document text is sent to Google; do not enable it for confidential documents without approval.
6. No audit log of who viewed or changed a record.
