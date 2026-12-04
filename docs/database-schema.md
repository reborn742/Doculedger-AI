# Database schema

SQLAlchemy models on SQLite (`DATABASE_URL` can point to PostgreSQL). Tables are created automatically on startup.

```mermaid
erDiagram
    documents ||--o{ processing_attempts : has
    documents ||--o| processing_jobs : retries
    processing_attempts ||--o| invoice_records : produces
    processing_attempts ||--o{ document_embeddings : chunks
    invoice_records ||--o{ validation_issues : has

    documents {
        int id PK
        string filename
        string file_sha256
        int file_size
        string mime_type
        text storage_path
        string status
        datetime created_at
        datetime updated_at
    }
    processing_attempts {
        int id PK
        int document_id FK
        int attempt_number
        string status
        text extracted_text
        text error_message
        datetime started_at
        datetime completed_at
    }
    invoice_records {
        int id PK
        int document_id FK
        int attempt_id FK
        string invoice_number
        string invoice_number_key
        string invoice_date
        string supplier_name
        string supplier_key
        string customer_name
        numeric subtotal
        numeric tax
        numeric total
        string currency
        json line_items
        json extraction_data
        datetime created_at
    }
    validation_issues {
        int id PK
        int invoice_record_id FK
        string code
        string severity
        string field_name
        text message
        bool requires_review
        datetime created_at
    }
    document_embeddings {
        int id PK
        int attempt_id FK
        int chunk_index
        text chunk_text
        json embedding
        string model_name
        datetime created_at
    }
    processing_jobs {
        int document_id PK
        int retries
        datetime updated_at
    }
```

## Tables

- **documents**: upload metadata and current status (`queued`, `processing`, `completed`, `failed`, ...). `file_sha256` is indexed and used for duplicate-file detection.
- **processing_attempts**: processing history, one row per run, with extracted text, errors and timestamps. Reprocessing adds a new attempt rather than overwriting history.
- **invoice_records**: structured result. `invoice_number_key` and `supplier_key` are normalized values used for duplicate-invoice detection and cross-document matching. `extraction_data` keeps the full result: per-field evidence, extraction method, uncertain fields, warnings.
- **validation_issues**: each finding with `code`, `severity`, `field_name`, `message` and whether it `requires_review`.
- **document_embeddings**: text chunks and their vectors for semantic search; `model_name` records which model produced them.
- **processing_jobs**: retry counter used by the job worker.

Search: keyword filtering queries `invoice_records` and `processing_attempts.extracted_text`; semantic search embeds the query and ranks `document_embeddings` by cosine similarity, optionally boosted by lexical matches (hybrid mode).

Limits: no migrations tool is configured (tables are auto-created); embeddings are stored as JSON, not a native vector type.
