# DocuLedger AI

Document Intelligence and Invoice Verification Prototype

DocuLedger AI is an assessment prototype for ingesting business documents, extracting invoice information, validating extracted records, comparing invoices across documents, and exposing the results through a REST API and React interface.

> **Status and scope:** This repository demonstrates a working prototype. It is not a production-ready accounting or financial system. Extraction and validation results require human review.

## Features implemented

### Document ingestion and processing

Supported input formats:

- PDF
- JPG / JPEG
- PNG
- TIFF
- XLSX
- XLS
- CSV

The processing components support digital PDF text extraction, OCR for scanned PDFs and images using Tesseract, multi-page PDF processing, multi-frame TIFF processing, and spreadsheet parsing across worksheets.

### Invoice extraction

The extraction data model represents:

- Invoice number and date
- Supplier and customer
- Subtotal, tax, total, and currency
- Line items

**Important implementation disclosure:** The current `invoice_extractor.py` implementation is rule/regular-expression based. An LLM/Ollama extraction integration is not part of the current verified working pipeline. Do not describe the current extractor as LLM-powered.

### Validation and cross-document verification

The validation layer checks missing or invalid fields, numeric inconsistencies, duplicate invoice records, and conditions requiring manual review.

Cross-document verification supports:

- PDF-to-PDF comparison
- PDF-to-spreadsheet comparison

It compares invoice identity and available invoice fields, and reports matches, mismatches, incomplete data, and fields that cannot be compared. Verification does not automatically change stored invoice records.

### API

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Health check |
| POST | `/api/documents/upload` | Upload multiple documents |
| POST | `/api/documents/verify` | Verify two processed documents |
| GET | `/api/documents/{document_id}/status` | Processing status |
| GET | `/api/documents/{document_id}/results` | Extraction and validation results |
| GET | `/api/documents/search` | Keyword-based document search |
| PATCH | `/api/documents/{document_id}/corrections` | Correct invoice fields |
| POST | `/api/documents/{document_id}/reprocess` | Reprocess a document |

### Frontend

The React + TypeScript + Vite frontend provides document upload, monitoring, inspection, review, correction, and search interfaces.

## Architecture

See:

- [`docs/architecture.md`](docs/architecture.md)
- [`docs/database-schema.md`](docs/database-schema.md)
- [`docs/ai-prompts-and-disclosure.md`](docs/ai-prompts-and-disclosure.md)

## Technology

- Frontend: React, TypeScript, Vite
- Backend: Python, FastAPI, Pydantic
- Persistence: SQLAlchemy and SQLite
- PDF: PyMuPDF
- OCR: Tesseract / pytesseract
- Images: Pillow and OpenCV
- Spreadsheets: pandas, openpyxl, xlrd
- Tests: pytest and HTTPX

## Project structure

```text
DocuLedger-AI/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── core/
│   │   ├── database/
│   │   ├── extraction/
│   │   ├── processors/
│   │   ├── services/
│   │   └── validation/
│   ├── tests/
│   └── requirements.txt
├── frontend/
│   ├── public/
│   └── src/
├── docs/
├── evaluation/
└── README.md
```

## Setup

### Prerequisites

- Python 3.11
- Node.js and npm
- Tesseract OCR installed on the machine

On Windows, a common Tesseract executable location is:

```text
C:\Program Files\Tesseract-OCR\tesseract.exe
```

The application environment must be able to locate the Tesseract executable. The project has been developed with a local SQLite database.

### Backend

From the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt

$env:PYTHONPATH = "$PWD\backend"

.\.venv\Scripts\python.exe -m uvicorn app.api.main:app --reload --port 8001
```

Health endpoint: `http://127.0.0.1:8001/health`

Interactive API documentation: `http://127.0.0.1:8001/docs`

### Frontend

In a separate PowerShell terminal:

```powershell
cd frontend
npm install
npm.cmd run dev
```

Production build and lint:

```powershell
npm.cmd run build
npm.cmd run lint
```

## Tests and verification

Backend test command, from the repository root:

```powershell
$env:PYTHONPATH = "$PWD\backend"

.\.venv\Scripts\python.exe -m pytest .\backend\tests -q
```

The reported backend test result was **117 passed, with 3 warnings**. The warnings were framework/client deprecation notices.

The reported frontend ESLint check and production build also completed successfully.

### Synthetic evaluation

A controlled synthetic evaluation was run against three generated digital-text PDF invoices using the project's `DocumentProcessor` and current rule-based `InvoiceExtractor`.

| Metric | Measured result |
|---|---:|
| Synthetic PDF documents | 3 |
| Processing success rate | 100.00% |
| Field-level exact-match accuracy | 100.00% (27/27) |
| Fully correct document rate | 100.00% |
| Mean processing + extraction time | 0.031169 seconds |

The benchmark measures these three synthetic examples only. It does not establish real-world invoice extraction accuracy or evaluate OCR, image processing, spreadsheet extraction, or generalization to unseen invoice formats.

See [`evaluation/synthetic_evaluation_report.md`](evaluation/synthetic_evaluation_report.md) for the detailed results and methodology.

To reproduce the evaluation from the repository root:

```powershell
$env:PYTHONPATH = "$PWD\backend"

.\.venv\Scripts\python.exe .\evaluation\run_synthetic_evaluation.py
```

## Known limitations

1. Invoice extraction is currently rule/regular-expression based; LLM extraction is not integrated into the verified pipeline.
2. Search is keyword-based, not semantic/vector search.
3. Background processing uses FastAPI process-local background tasks, not a durable distributed queue.
4. SQLite is the configured database; PostgreSQL deployment has not been verified.
5. Authentication and authorization are not implemented.
6. Real-world extraction accuracy, throughput, 1,000-page PDF performance, and representative failure rates have not been established.
7. The current synthetic evaluation is small and does not replace evaluation on a representative labeled real-document dataset.
8. Human review is required before relying on extracted invoice values.

## Responsible use

Do not use this prototype for autonomous payment approval or as a source of independently verified financial facts. Review flagged and uncertain values against the original document. Do not process confidential business documents in an environment without appropriate security and access controls.