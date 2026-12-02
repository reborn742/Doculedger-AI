# Database Schema

## 1. Overview

The persistence layer uses SQLAlchemy models and a SQLite database. The primary records represent uploaded documents, processing attempts, extracted invoice records, and validation issues.

## 2. Entity relationship diagram

```mermaid
erDiagram
    DOCUMENT_RECORD ||--o{ PROCESSING_ATTEMPT : has
    PROCESSING_ATTEMPT ||--o| INVOICE_RECORD : produces
    INVOICE_RECORD ||--o{ VALIDATION_ISSUE_RECORD : has

    DOCUMENT_RECORD {
        integer id PK
        string filename
        string sha256
        integer file_size
        string mime_type
        string storage_path
        string status
        datetime created_at
        datetime updated_at
    }

    PROCESSING_ATTEMPT {
        integer id PK
        integer document_id FK
        integer attempt_number
        string status
        text extracted_text
        text error_message
        datetime started_at
        datetime completed_at
    }

    INVOICE_RECORD {
        integer id PK
        integer document_id FK
        integer attempt_id FK
        string invoice_number
        string invoice_date
        string supplier_name
        string customer_name
        decimal subtotal
        decimal tax
        decimal total
        string currency
        json line_items
        json extraction_data
        datetime created_at
    }

    VALIDATION_ISSUE_RECORD {
        integer id PK
        integer invoice_record_id FK
        string code
        string severity
        string field
        text message
        boolean requires_review
        datetime created_at
    }
```

## 3. Tables

### DocumentRecord

Stores uploaded document metadata and processing status.

- `id`: document identifier.
- `filename`: original or sanitized filename.
- `sha256`: content hash used for duplicate detection.
- `file_size`: stored file size.
- `mime_type`: detected or assigned media type.
- `storage_path`: local storage location.
- `status`: current document processing state.
- `created_at`, `updated_at`: lifecycle timestamps.

### ProcessingAttempt

Stores each processing run for a document.

- `document_id`: parent document reference.
- `attempt_number`: sequential attempt number.
- `status`: processing state.
- `extracted_text`: text produced by document processing.
- `error_message`: failure details when processing fails.
- `started_at`, `completed_at`: processing timestamps.

### InvoiceRecord

Stores the structured extraction associated with a processing attempt.

- `document_id`, `attempt_id`: source document and processing attempt.
- Invoice fields: number, date, supplier, customer, subtotal, tax, total, currency.
- `line_items`: serialized line-item data.
- `extraction_data`: serialized extraction result and associated data.
- `created_at`: record creation timestamp.

### ValidationIssueRecord

Stores validation findings associated with an invoice record.

- `invoice_record_id`: parent invoice reference.
- `code`, `severity`, `field`, `message`: issue classification and explanation.
- `requires_review`: whether human review is required.
- `created_at`: issue timestamp.

## 4. Relationship summary

- One document can have multiple processing attempts.
- A processing attempt can produce an invoice record.
- An invoice record can have multiple validation issues.

This document describes the current model structure. It does not claim database migration, production backup, retention, or multi-database deployment capabilities.
