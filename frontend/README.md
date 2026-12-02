# DocuLedger AI

AI-Powered Document Intelligence System

DocuLedger AI is a document-processing prototype designed to extract structured invoice information from PDFs, scanned documents, images, and spreadsheets. It provides document processing, invoice validation, cross-document verification, searchable records, and a web interface for reviewing extracted information.

> **Project status:** Assessment prototype. This repository is not a production-ready financial or accounting system. Extraction results require human verification, especially when documents are scanned, unclear, or contain inconsistent information.

## 1. Core Features

### Document ingestion and processing

Supported formats:

- PDF
- JPG and JPEG
- PNG
- TIFF
- XLSX
- XLS
- CSV

Processing capabilities include:

- Digital PDF text extraction.
- OCR for scanned PDFs and image documents using Tesseract.
- Multi-page PDF processing.
- Multi-frame TIFF processing.
- Spreadsheet parsing across multiple worksheets.
- CSV parsing with automatic delimiter detection.
- Handling of empty, invalid, and unsupported input files.

### Invoice information extraction

The extraction pipeline identifies the following invoice fields:

- Invoice number
- Invoice date
- Supplier name
- Customer name
- Subtotal
- Tax
- Total
- Currency
- Line items

Extracted values are represented using structured Pydantic models. Missing or uncertain values are not intentionally filled with invented information.

**Current extraction implementation:** deterministic, rule-based and regular-expression extraction. An LLM-backed extraction component is not currently integrated into the working pipeline.

### Validation

The validation layer checks for:

- Missing required invoice fields.
- Invalid or inconsistent numeric values.
- Duplicate invoice records.
- Subtotal, tax, and total inconsistencies.
- Line-item calculation inconsistencies.
- Records that require manual review.

### Cross-document verification

The system supports:

- PDF-to-PDF invoice verification.
- PDF-to-spreadsheet invoice verification.

Verification compares invoice identity and available fields, including invoice number, supplier, customer, date, subtotal, tax, total, and currency.

Results identify matching, mismatching, incomplete, and non-comparable information. Verification does not automatically modify stored invoice records.

### Backend API

Implemented REST endpoints:

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Health check |
| POST | `/api/documents/upload` | Upload multiple documents |
| POST | `/api/documents/verify` | Compare two processed documents |
| GET | `/api/documents/{document_id}/status` | Retrieve processing status |
| GET | `/api/documents/{document_id}/results` | Retrieve extraction and validation results |
| GET | `/api/documents/search` | Search stored documents |
| PATCH | `/api/documents/{document_id}/corrections` | Correct extracted invoice fields |
| POST | `/api/documents/{document_id}/reprocess` | Reprocess a document |

The upload and reprocessing endpoints use background tasks for processing.

### Frontend

The React and TypeScript frontend provides the document-management interface for uploading, monitoring, inspecting, reviewing, correcting, and searching documents.

## 2. Architecture

```mermaid
flowchart TD
    A[React + TypeScript Frontend] --> B[FastAPI REST API]
    B --> C[Document Service]
    C --> D[File Storage]
    C --> E[Document Processor]
    C --> F[Spreadsheet Processor]
    E --> G[PDF Text Extraction]
    E --> H[Tesseract OCR]
    F --> I[Pandas / OpenPyXL / xlrd]
    G --> J[Invoice Extraction]
    H --> J
    I --> J
    J --> K[Invoice Validation]
    K --> L[SQLAlchemy Repository]
    L --> M[(SQLite Database)]
    M --> N[Cross-Document Verification]
    B --> N
```

## 3. Technology Stack

| Component | Technology |
|---|---|
| Frontend | React, TypeScript, Vite |
| Backend | Python, FastAPI |
| Data validation | Pydantic |
| Database | SQLite |
| ORM | SQLAlchemy |
| PDF processing | PyMuPDF |
| OCR | Tesseract, pytesseract |
| Image processing | Pillow, OpenCV |
| Spreadsheet processing | Pandas, OpenPyXL, xlrd |
| Testing | Pytest, HTTPX |

## 4. Database Design

The database uses the following main entities:

- **DocumentRecord:** document metadata, file hash, size, MIME type, storage location, and processing status.
- **ProcessingAttempt:** processing attempt number, status, extracted text, error details, and timestamps.
- **InvoiceRecord:** extracted invoice fields, line items, and extraction data.
- **ValidationIssueRecord:** validation code, severity, affected field, message, and manual-review requirement.

A document can have multiple processing attempts. Each processing attempt can be associated with an extracted invoice record.

## 5. Project Structure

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
│   ├── src/
│   ├── package.json
│   └── vite.config.ts
├── docs/
├── evaluation/
├── tests/
├── .gitignore
└── README.md
```

## 6. Setup and Execution

### Prerequisites

- Python 3.11
- Node.js and npm
- Tesseract OCR
- Git

Tesseract must be installed and accessible to `pytesseract`. On Windows, the default installation location is commonly:

```text
C:\Program Files\Tesseract-OCR\tesseract.exe
```

### Backend setup

From the project root in PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r .\backend\requirements.txt
$env:PYTHONPATH = "$PWD\backend"
```

Start the backend:

```powershell
python -m uvicorn app.api.main:app --reload --port 8001
```

API health check:

```text
http://127.0.0.1:8001/health
```

Interactive API documentation:

```text
http://127.0.0.1:8001/docs
```

### Frontend setup

Open a separate PowerShell terminal:

```powershell
cd frontend
npm install
npm.cmd run dev
```

Build the frontend:

```powershell
npm.cmd run build
```

Run frontend linting:

```powershell
npm.cmd run lint
```

## 7. Testing

Backend tests:

```powershell
$env:PYTHONPATH = "$PWD\backend"
python -m pytest .\backend\tests -q
```

The reported backend test result during development was:

- **117 passed**
- **3 warnings**

Frontend verification:

```powershell
cd frontend
npm.cmd run lint
npm.cmd run build
```

The latest reported frontend lint and production build both completed successfully.

These results describe the development verification performed so far. They are not a substitute for a separately documented evaluation using a labeled invoice dataset.

## 8. Current Limitations

The following limitations should be considered before using the system beyond its assessment-prototype scope:

1. Invoice extraction currently uses deterministic rules and regular expressions rather than an integrated LLM.
2. Search currently uses keyword-based filtering, not semantic/vector search.
3. Background processing uses FastAPI process-local background tasks rather than a durable distributed job queue.
4. SQLite is the configured database; PostgreSQL deployment has not been verified.
5. Authentication and role-based access control are not implemented.
6. OCR and extraction accuracy have not yet been established through a sufficiently documented labeled evaluation dataset.
7. Large-scale processing performance, including the assessment's approximately 1,000-page PDF scenario, has not been independently benchmarked.
8. Extracted information and automated validation results require human review.

## 9. Responsible Use

- Do not treat extracted invoice values as independently verified financial facts.
- Review uncertain and flagged fields before using extracted information.
- Preserve original documents for comparison.
- Do not use this prototype as an autonomous payment-approval or accounting system.
- Avoid uploading confidential business documents to an environment without appropriate access controls and security measures.

## 10. Assessment Deliverables

The repository is intended to demonstrate document ingestion, extraction, validation, API development, database persistence, frontend integration, cross-document verification, and automated testing.

A separate evaluation report with measured extraction accuracy, processing time, document success rate, and failure rate is still required. Architecture and database documentation, AI prompt disclosure, and a recorded walkthrough should also be maintained as separate assessment deliverables.

---

"DocuLedger AI — Document Intelligence and Invoice Verification Prototype"