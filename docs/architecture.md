# System Architecture

## 1. Overview

DocuLedger AI is organized as a React frontend, a FastAPI backend, processing and extraction modules, validation and verification services, and a SQLAlchemy persistence layer backed by SQLite.

```mermaid
flowchart TD
    U[User] --> FE[React + TypeScript Frontend]
    FE --> API[FastAPI REST API]
    API --> DS[Document Service]
    DS --> FS[File Storage]
    DS --> DP[Document Processor]
    DS --> SP[Spreadsheet Processor]
    DP --> PDF[PDF text extraction]
    DP --> OCR[Tesseract OCR]
    SP --> TAB[CSV / Excel parsing]
    PDF --> EX[Invoice Extractor]
    OCR --> EX
    TAB --> EX
    EX --> VAL[Invoice Validator]
    VAL --> REPO[SQLAlchemy Repository]
    REPO --> DB[(SQLite)]
    API --> VERIFY[Cross-document Verifier]
    REPO --> VERIFY
    API --> SEARCH[Keyword Search]
    REPO --> SEARCH
```

## 2. Main components

| Component | Responsibility |
|---|---|
| `backend/app/api/main.py` | FastAPI application, request validation, endpoint orchestration, background-task scheduling |
| `backend/app/services/document_service.py` | Document registration and processing workflow |
| `backend/app/services/file_storage.py` | Local document file storage |
| `backend/app/processors/document_processor.py` | PDF and image text extraction/OCR |
| `backend/app/processors/spreadsheet_processor.py` | CSV and Excel parsing |
| `backend/app/extraction/invoice_extractor.py` | Rule-based invoice field extraction |
| `backend/app/extraction/invoice_models.py` | Pydantic invoice, line-item, evidence, and extraction-result models |
| `backend/app/validation/invoice_validator.py` | Invoice validation and review flags |
| `backend/app/services/cross_document_verifier.py` | PDF-to-PDF and PDF-to-spreadsheet comparison |
| `backend/app/database/models.py` | SQLAlchemy persistence models |
| `backend/app/database/repository.py` | Database access operations |
| `backend/app/database/session.py` | Database engine and session configuration |

## 3. Processing lifecycle

1. A client submits one or more documents to the upload endpoint.
2. The API validates and registers accepted documents.
3. Processing is scheduled using FastAPI background tasks.
4. The document service selects the PDF/image or spreadsheet processing path.
5. Text or tabular content is passed to the invoice extractor.
6. The extracted invoice is validated.
7. Processing attempt, extracted text, invoice data, and validation issues are persisted.
8. The client retrieves status and results through the API.
9. A user can submit corrections or request reprocessing.
10. Two completed documents can be compared through the cross-document verification endpoint.

## 4. Cross-document verification

The verifier supports PDF-to-PDF and PDF-to-spreadsheet comparisons. It checks invoice identity using normalized supplier and invoice-number values, then compares available invoice fields. Results distinguish matching, mismatching, incomplete, and non-comparable values. Verification is a review aid and does not silently overwrite stored invoice records.

## 5. Asynchronous processing and operational boundaries

The API uses FastAPI process-local background tasks for time-consuming processing. This is suitable for demonstrating asynchronous request handling in the prototype, but it is not a durable job queue. Tasks may be lost if the application process stops. A distributed queue and worker system would be needed for reliable production job orchestration.

## 6. Current boundaries

- SQLite is the configured database; PostgreSQL operation has not been verified.
- Search is keyword-based.
- No authentication/authorization layer is currently implemented.
- The current invoice extractor is rule-based; no LLM-backed extraction is integrated in the verified pipeline.
- Large-document throughput and the approximately 1,000-page scenario require dedicated benchmarking.
