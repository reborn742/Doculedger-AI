# DocuLedger AI

AI-powered document intelligence for invoices: ingest PDFs, scans, images, Excel and CSV files, extract structured invoice data, validate it, cross-check documents, and search everything through a REST API and a React interface.

> **Scope:** assessment prototype. Extraction is assisted by rules and (optionally) an LLM, but every result must be reviewed by a human before it is relied on.

## What it does

| Task | Implementation |
|---|---|
| 1. Document processing | PDF (PyMuPDF text layer, Tesseract OCR fallback for scanned pages), JPG/PNG/TIFF (OpenCV + Tesseract, multi-frame TIFF), XLSX/XLS/CSV (pandas, openpyxl, xlrd; all sheets; uneven CSV rows tolerated). Corrupt or mismatched files are rejected cleanly. |
| 2. AI extraction | Rule-based extractor always runs. If `GEMINI_API_KEY` is set, Gemini also extracts the fields as JSON. Every LLM value must be found in the source text or it is discarded. If LLM and rules disagree the field is marked uncertain. Missing values stay `null`. |
| 3. Validation | Missing fields, invalid numbers, duplicate invoices, subtotal + tax vs total, line-item sum vs subtotal. Anything doubtful is flagged for manual review. |
| 4. Backend API | FastAPI: upload, status, results, search, corrections, reprocess, delete, cross-document verify. Processing runs in background tasks plus a database-backed recovery worker (restart recovery, automatic retries with backoff). |
| 5. Database and search | SQLite via SQLAlchemy (documents, attempts, invoices, validation issues, embeddings, jobs). Keyword filtering plus semantic search using local FastEmbed multilingual embeddings. |
| 6. Frontend | React + TypeScript + Vite: multi-file upload, progress monitoring, extracted-data inspection, validation errors, corrections, search (keyword / semantic / hybrid). |
| 7. Tests and evaluation | pytest suite and a labeled synthetic evaluation (see below). |

## Design decisions

- **SQLite instead of PostgreSQL:** zero-setup for reviewers. All access goes through SQLAlchemy, so changing `DATABASE_URL` is the migration path.
- **Local embeddings (FastEmbed) instead of a vector database:** keeps documents on the machine and avoids another service. Vectors are stored as JSON and compared in-process; fine for thousands of chunks, not millions.
- **Database-backed worker instead of Redis/BullMQ:** one fewer moving part, jobs survive restarts. Limit: single API process. Scaling out means moving to Redis + Celery/BullMQ.
- **LLM is optional and untrusted:** the model can only confirm or add values that literally appear in the document text.
- **Python backend (FastAPI)** instead of Node/NestJS because the OCR and spreadsheet tooling is Python-native.

## Architecture and docs

- [Architecture](docs/architecture.md)
- [Security](docs/security.md)
- [Database schema](docs/database-schema.md)
- [AI prompts and AI-assistance disclosure](docs/ai-prompts-and-disclosure.md)
- [Evaluation report](evaluation/evaluation_report.md) and [method](evaluation/README.md)
- [Latest automated test output](docs/test-results.txt)
- [Walkthrough script](WALKTHROUGH.md)

## Setup (Windows PowerShell)

### Prerequisites

- Python 3.11
- Node.js 18+ and npm
- [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) (default path `C:\Program Files\Tesseract-OCR\tesseract.exe`)

### Backend

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt
$env:PYTHONPATH = "$PWD\backend"
.\.venv\Scripts\python.exe -m uvicorn app.api.main:app --port 8001
```

- Health: http://127.0.0.1:8001/health
- Interactive API docs: http://127.0.0.1:8001/docs

### Frontend

```powershell
cd frontend
npm install
npm.cmd run dev
```

Open http://127.0.0.1:5173.

### Configuration

Copy `.env.example` for reference and set variables with `$env:NAME = "value"` before starting the backend.

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | empty | Enables LLM extraction (free key: aistudio.google.com/apikey). Empty means rules only. |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Model used for extraction |
| `API_KEY` | empty | If set, `/api/*` requires header `X-API-Key`. Put the same value in `frontend/.env.local` as `API_KEY=...`; the Vite dev proxy adds the header. |
| `CORS_ORIGINS` | local Vite origins | Allowed browser origins |
| `MAX_UPLOAD_MB` | 100 | Upload size cap |
| `RATE_LIMIT_PER_MIN` | 120 | Per-IP request limit (0 disables) |
| `STRICT_FILE_SIGNATURES` | true | Reject files whose content does not match their extension |
| `JOB_WORKER_ENABLED`, `JOB_MAX_RETRIES` | true, 2 | Recovery worker and retry count |

> When `GEMINI_API_KEY` is set, document text is sent to Google. Do not enable it for confidential documents without approval.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Health check |
| POST | `/api/documents/upload` | Upload one or more files (returns 202, processes in background) |
| GET | `/api/documents/{id}/status` | Processing status |
| GET | `/api/documents/{id}/results` | Extracted invoice, evidence, validation issues |
| GET | `/api/documents/search` | Search, `mode=keyword|semantic|hybrid` |
| PATCH | `/api/documents/{id}/corrections` | Manual corrections (re-validated) |
| POST | `/api/documents/{id}/reprocess` | Reprocess a failed or existing document |
| POST | `/api/documents/verify` | PDF-to-PDF / PDF-to-Excel cross-verification |
| DELETE | `/api/documents/{id}` | Delete a document |

## Tests

```powershell
Remove-Item Env:API_KEY -ErrorAction SilentlyContinue
$env:PYTHONPATH = "$PWD\backend"
.\.venv\Scripts\python.exe -m pytest .\backend\tests -q
```

Tests cover document processing, OCR, spreadsheet parsing, extraction (rules and LLM with a mocked transport), validation, API endpoints, security, the job queue, and failure scenarios (corrupt files, wrong extensions, empty files). The test environment ignores `API_KEY` and `GEMINI_API_KEY`. One OCR test depends on a Windows font and can fail on other platforms.

## Evaluation

```powershell
$env:PYTHONPATH = "$PWD\backend"
.\.venv\Scripts\python.exe .\evaluation\run_evaluation.py
```

The script generates a deterministic labeled dataset (74 valid files across 11 types plus 5 corrupted files), runs the real pipeline, and also processes a 1000-page PDF. Measured results (rules-only mode, this machine):

| Metric | Result |
|---|---:|
| Processing success rate (valid files) | 100.0% |
| Corrupt files rejected cleanly | 5 / 5 |
| Field-level accuracy | 93.4% |
| Fully correct documents | 91.9% |
| Imperfect documents flagged for review | 100.0% |
| Time per document mean / median / p95 | 0.87s / 0.02s / 3.80s |
| 1000-page digital PDF | 0.4s |

Weak spot: very poor-quality images (blurry, noisy, low resolution) reach only 18.5% field accuracy. All of them are flagged for manual review. See the full report for per-type and per-field numbers.

**Honest limits:** the data is synthetic, so this shows pipeline behavior on controlled layouts, not real-world invoice accuracy. The 1000-page test is a digital-text PDF; a 1000-page scanned PDF would need OCR on every page and take far longer (roughly 2 seconds per page on this machine).

## Known limitations

1. Single-process job worker; horizontal scaling needs Redis + Celery/BullMQ.
2. SQLite only; PostgreSQL not tested.
3. Semantic search compares vectors in-process; no dedicated vector database.
4. Authentication is a single shared API key, not per-user accounts.
5. Evaluation uses synthetic invoices; LLM-path accuracy is only measured if a key is supplied when running the evaluation.
6. Very poor-quality images extract badly (flagged for review).

## Responsible use

Do not use this prototype for autonomous payment approval. Review flagged and uncertain values against the original document.
