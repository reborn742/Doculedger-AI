# Architecture

## 1. Overview

React frontend, FastAPI backend, processing and extraction modules, validation and verification services, and a SQLAlchemy persistence layer on SQLite. Time-consuming work (OCR, LLM calls) runs outside the request cycle.

```mermaid
flowchart TD
    U[User] --> FE[React + TypeScript frontend]
    FE -->|X-API-Key via dev proxy| SEC[Security middleware: auth, rate limit, size limit, CORS, headers]
    SEC --> API[FastAPI REST API]
    API --> SIG[File signature check]
    SIG --> DS[Document service]
    DS --> FS[(File storage)]
    DS --> DP[Document processor]
    DS --> SP[Spreadsheet processor]
    DP --> PDF[PDF text layer - PyMuPDF]
    DP --> OCR[OCR - OpenCV + Tesseract]
    SP --> TAB[CSV / XLSX / XLS - pandas]
    PDF --> HX[Hybrid extractor]
    OCR --> HX
    TAB --> HX
    HX --> RULES[Rule-based extractor]
    HX -.optional.-> LLM[Gemini API]
    LLM --> GROUND[Grounding check: value must appear in source text]
    GROUND --> HX
    HX --> VAL[Invoice validator]
    VAL --> REPO[SQLAlchemy repository]
    REPO --> DB[(SQLite)]
    WORKER[Job worker thread] --> DS
    WORKER --> DB
    API --> SEARCH[Keyword + semantic search - FastEmbed]
    SEARCH --> DB
    API --> VERIFY[Cross-document verifier]
    VERIFY --> DB
```

## 2. Components

| Component | Responsibility |
|---|---|
| `app/api/main.py` | Endpoints, validation of requests, background-task scheduling, startup/shutdown of the worker |
| `app/core/security.py` | API-key auth, per-IP rate limit, request-size cap, CORS, security headers, file-signature check |
| `app/services/document_service.py` | Processing workflow: choose processor, extract, validate, persist |
| `app/services/job_queue.py` | Database-backed worker: restart recovery, orphan pickup, retry with backoff |
| `app/services/file_storage.py` | Local file storage with generated names |
| `app/processors/document_processor.py` | PDF text, scanned-PDF/image OCR, multi-frame TIFF |
| `app/processors/spreadsheet_processor.py` | CSV/XLSX/XLS parsing, all sheets, key-value and tabular layouts |
| `app/extraction/invoice_extractor.py` | Rule/regex extraction |
| `app/extraction/hybrid_extractor.py` | Optional Gemini extraction, grounding check, disagreement flagging, fallback |
| `app/validation/invoice_validator.py` | Missing/invalid fields, arithmetic checks, duplicate detection, review flags |
| `app/services/cross_document_verifier.py` | PDF-to-PDF and PDF-to-spreadsheet comparison |
| `app/services/semantic_search.py` | Chunking, local embeddings, cosine similarity, hybrid lexical boost |
| `app/database/*` | Models, repository, engine/session |

## 3. Processing lifecycle

1. Client uploads files. Middleware checks API key, rate limit and size.
2. Each file's extension and content signature are checked; mismatches are rejected.
3. The document is stored, registered as `queued`, and a background task starts processing (HTTP 202).
4. The service picks the PDF/image or spreadsheet path. Scanned pages fall back to OCR.
5. The hybrid extractor runs the rules; if a Gemini key exists it also asks the LLM, drops any value not present in the text, and marks disagreements as uncertain.
6. The validator checks the result and sets review flags.
7. Attempt, text, invoice record, validation issues and embeddings are saved; status becomes `completed` or `failed`.
8. The worker re-queues documents stuck in `processing` after a restart, claims documents stuck in `queued`, and retries failed ones up to `JOB_MAX_RETRIES` with exponential backoff.
9. Users read results, correct values (re-validated), reprocess, search, or verify two documents against each other.

## 4. Failure handling

| Failure | Behavior |
|---|---|
| Corrupt/truncated/garbage file, wrong extension | Rejected or marked `failed` with an error message; never crashes the worker |
| OCR finds no text | Marked for manual review |
| LLM timeout, 429, bad JSON, or no key | Falls back to rule results with a warning |
| Server restart mid-processing | Worker puts the document back in the queue |
| Repeated failure | Stays `failed` after retries; manual reprocess available |

## 5. Security

API-key authentication (optional, constant-time compare), 120 req/min/IP rate limit, 100 MB request cap, file-signature validation, restricted CORS, security headers, generated storage filenames, and the key kept server-side in the Vite proxy. The LLM can never write a value that is not in the document.

## 6. Scalability and boundaries

- Single API process with an in-process worker. For multiple workers use Redis + Celery/BullMQ; the database-queue design maps directly onto that.
- SQLite is single-writer. Use PostgreSQL via `DATABASE_URL` for concurrent load.
- Embeddings are compared in-process. Use pgvector or a vector database beyond tens of thousands of chunks.
- Digital PDFs are fast (a 1000-page text PDF processed in under a second); OCR cost scales linearly with page count (roughly 2 s per scanned page).
