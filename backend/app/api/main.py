
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    HTTPException,
    UploadFile,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database.models import (
    DocumentRecord,
    InvoiceRecord,
    ProcessingAttempt,
    ValidationIssueRecord,
)
from app.database.repository import DocumentRepository
from app.database.session import SessionLocal, engine, initialize_database
from app.extraction.invoice_models import (
    FieldEvidence,
    InvoiceData,
    InvoiceExtractionResult,
    InvoiceLineItem,
)
from app.services.cross_document_verifier import CrossDocumentVerifier
from app.services.document_service import (
    DocumentService,
    SUPPORTED_EXTENSIONS,
)
from app.core.limits import (
    MAX_FILES_PER_REQUEST,
    MAX_SEARCH_QUERY_CHARS,
    read_upload_limited,
    sanitize_filename,
)
from app.core.security import install_security, validate_file_signature
from app.services.file_storage import LocalFileStorage
from app.services.job_queue import start_job_worker, stop_job_worker
from app.services.semantic_search import SemanticSearchService
from app.validation.invoice_validator import InvoiceValidator


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    initialize_database(engine)
    start_job_worker(lambda: SessionLocal(), process_document_background)

    try:
        yield
    finally:
        stop_job_worker()


app = FastAPI(
    title="DocuLedger AI API",
    description=(
        "Document ingestion, invoice extraction, validation, "
        "cross-document verification, search, correction, "
        "and reprocessing API."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

service = DocumentService()
repository = DocumentRepository()
storage = LocalFileStorage()
validator = InvoiceValidator()
cross_document_verifier = CrossDocumentVerifier()
semantic_search_service = SemanticSearchService()

install_security(app)


def get_db():
    session = SessionLocal()

    try:
        yield session
    finally:
        session.close()


class InvoiceCorrectionRequest(BaseModel):
    """Fields that may be manually corrected by a reviewer."""

    model_config = ConfigDict(extra="forbid")

    invoice_number: str | None = None
    invoice_date: str | None = None
    supplier_name: str | None = None
    customer_name: str | None = None
    subtotal: Any | None = None
    tax: Any | None = None
    total: Any | None = None
    currency: str | None = None
    line_items: list[InvoiceLineItem] | None = None


class CrossDocumentVerificationRequest(BaseModel):
    """Identifies two documents for cross-document verification."""

    model_config = ConfigDict(extra="forbid")

    first_document_id: int = Field(gt=0)
    second_document_id: int = Field(gt=0)


def document_summary(
    document: DocumentRecord,
    latest_attempt: ProcessingAttempt | None = None,
) -> dict[str, Any]:
    return {
        "id": document.id,
        "filename": document.filename,
        "file_size": document.file_size,
        "mime_type": document.mime_type,
        "status": document.status,
        "created_at": document.created_at,
        "updated_at": document.updated_at,
        "latest_attempt": (
            {
                "id": latest_attempt.id,
                "attempt_number": latest_attempt.attempt_number,
                "status": latest_attempt.status,
                "error_message": latest_attempt.error_message,
                "started_at": latest_attempt.started_at,
                "completed_at": latest_attempt.completed_at,
            }
            if latest_attempt
            else None
        ),
    }


def get_latest_attempt(
    session: Session,
    document_id: int,
) -> ProcessingAttempt | None:
    statement = (
        select(ProcessingAttempt)
        .where(ProcessingAttempt.document_id == document_id)
        .order_by(ProcessingAttempt.attempt_number.desc())
        .limit(1)
    )

    return session.scalars(statement).first()


def get_document_or_404(
    session: Session,
    document_id: int,
) -> DocumentRecord:
    document = session.get(DocumentRecord, document_id)

    if document is None:
        raise HTTPException(
            status_code=404,
            detail="Document not found.",
        )

    return document


def process_document_background(document_id: int) -> None:
    """
    Process one registered document using an independent DB session.

    FastAPI BackgroundTasks are process-local and are not a durable
    queue. A server restart can interrupt a running task.
    """

    session = SessionLocal()

    try:
        document = session.get(DocumentRecord, document_id)

        if document is None:
            return

        if not document.storage_path:
            document.status = "failed"
            session.commit()
            return

        file_bytes = storage.read(document.storage_path)

        service.process_registered_document(
            session=session,
            document_id=document_id,
            file_bytes=file_bytes,
        )

        session.commit()

        # Semantic indexing is deliberately separate from invoice processing.
        # A missing local model or embedding error must not change a successful
        # extraction into a failed document.
        latest_attempt = get_latest_attempt(session, document_id)
        attempt_id = (
            latest_attempt.id
            if latest_attempt is not None
            and latest_attempt.status == "completed"
            else None
        )

        if attempt_id is not None:
            indexing_session = SessionLocal()
            try:
                attempt_to_index = indexing_session.get(
                    ProcessingAttempt,
                    attempt_id,
                )
                if attempt_to_index is not None:
                    semantic_search_service.index_attempt(
                        indexing_session,
                        attempt_to_index,
                    )
                    indexing_session.commit()
            except Exception:
                indexing_session.rollback()
            finally:
                indexing_session.close()

    except Exception:
        session.rollback()

        document = session.get(DocumentRecord, document_id)

        if document is not None:
            document.status = "failed"
            session.commit()

    finally:
        session.close()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/documents/upload", status_code=202)
async def upload_documents(
    background_tasks: BackgroundTasks,
    files: list[UploadFile] = File(...),
    session: Session = Depends(get_db),
) -> dict[str, Any]:

    if not files:
        raise HTTPException(
            status_code=400,
            detail="At least one file is required.",
        )

    if len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(
            status_code=400,
            detail=f"At most {MAX_FILES_PER_REQUEST} files per request.",
        )

    results = []

    for uploaded_file in files:
        filename = sanitize_filename(uploaded_file.filename)

        try:
            file_bytes = await read_upload_limited(uploaded_file, filename)

            if not file_bytes:
                raise ValueError("The uploaded file is empty.")

            extension = (
                filename.rsplit(".", 1)[-1].lower()
                if "." in filename
                else ""
            )

            if f".{extension}" not in SUPPORTED_EXTENSIONS:
                raise ValueError(
                    f"Unsupported file format: {filename}"
                )

            validate_file_signature(filename, file_bytes)

            storage_path = storage.save(
                filename=filename,
                file_bytes=file_bytes,
            )

            try:
                result = service.register_upload(
                    session=session,
                    filename=filename,
                    file_bytes=file_bytes,
                    storage_path=storage_path,
                    mime_type=uploaded_file.content_type,
                )

                if result.status == "duplicate_file":
                    session.rollback()
                    storage.delete(storage_path)

                    results.append(result.to_dict())
                    continue

                document = session.get(
                    DocumentRecord,
                    result.document_id,
                )

                if document is None:
                    raise RuntimeError(
                        "Registered document could not be retrieved."
                    )

                document.status = "queued"
                session.commit()

                background_tasks.add_task(
                    process_document_background,
                    result.document_id,
                )

                results.append(result.to_dict())

            except Exception:
                session.rollback()
                storage.delete(storage_path)
                raise

        except ValueError as exc:
            results.append(
                {
                    "filename": filename,
                    "status": "rejected",
                    "errors": [str(exc)],
                }
            )

        finally:
            await uploaded_file.close()

    return {
        "uploaded_count": sum(
            item.get("status") == "queued"
            for item in results
        ),
        "rejected_or_duplicate_count": sum(
            item.get("status") != "queued"
            for item in results
        ),
        "documents": results,
    }


@app.post("/api/documents/verify")
def verify_documents(
    request: CrossDocumentVerificationRequest,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compare extracted invoice data from two supported documents."""

    if request.first_document_id == request.second_document_id:
        raise HTTPException(
            status_code=422,
            detail="Two distinct document IDs are required.",
        )

    first_document = get_document_or_404(
        session,
        request.first_document_id,
    )
    second_document = get_document_or_404(
        session,
        request.second_document_id,
    )

    first_attempt = get_latest_attempt(
        session,
        first_document.id,
    )
    second_attempt = get_latest_attempt(
        session,
        second_document.id,
    )

    if (
        first_attempt is None
        or first_attempt.status != "completed"
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Document {first_document.id} "
                "does not have a completed processing attempt."
            ),
        )

    if (
        second_attempt is None
        or second_attempt.status != "completed"
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Document {second_document.id} "
                "does not have a completed processing attempt."
            ),
        )

    first_invoice = session.scalars(
        select(InvoiceRecord).where(
            InvoiceRecord.attempt_id == first_attempt.id
        )
    ).first()

    second_invoice = session.scalars(
        select(InvoiceRecord).where(
            InvoiceRecord.attempt_id == second_attempt.id
        )
    ).first()

    if first_invoice is None or second_invoice is None:
        raise HTTPException(
            status_code=409,
            detail=(
                "Both documents must have extracted invoice records "
                "before verification."
            ),
        )

    try:
        result = cross_document_verifier.verify(
            first_document=first_document,
            first_invoice=first_invoice,
            second_document=second_document,
            second_invoice=second_invoice,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    return result


@app.delete("/api/documents/{document_id}")
def delete_document(
    document_id: int,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    Permanently delete a document and its related database records.

    Documents that are queued or processing cannot be deleted, because
    a background task may still be accessing their original file.
    """

    document = get_document_or_404(
        session,
        document_id,
    )

    if document.status.lower() in {"queued", "processing"}:
        raise HTTPException(
            status_code=409,
            detail=(
                "This document cannot be deleted while it is queued "
                "or processing. Wait until processing finishes, then retry."
            ),
        )

    storage_path = document.storage_path

    session.delete(document)
    session.commit()

    file_deleted = True
    warning = None

    if storage_path:
        try:
            storage.delete(storage_path)
        except (OSError, ValueError) as exc:
            file_deleted = False
            warning = (
                "The document record was deleted, but its stored file "
                f"could not be removed: {exc}"
            )

    return {
        "document_id": document_id,
        "status": "deleted",
        "file_deleted": file_deleted,
        "warning": warning,
    }


@app.get("/api/documents/{document_id}/status")
def get_document_status(
    document_id: int,
    session: Session = Depends(get_db),
) -> dict[str, Any]:

    document = get_document_or_404(
        session,
        document_id,
    )

    latest_attempt = get_latest_attempt(
        session,
        document_id,
    )

    return document_summary(
        document,
        latest_attempt,
    )


@app.get("/api/documents/{document_id}/results")
def get_document_results(
    document_id: int,
    session: Session = Depends(get_db),
) -> dict[str, Any]:

    document = get_document_or_404(
        session,
        document_id,
    )

    latest_attempt = get_latest_attempt(
        session,
        document_id,
    )

    if latest_attempt is None:
        return {
            "document": document_summary(document),
            "result": None,
        }

    invoice_statement = (
        select(InvoiceRecord)
        .where(InvoiceRecord.attempt_id == latest_attempt.id)
    )

    invoice_record = session.scalars(
        invoice_statement
    ).first()

    issues = []

    if invoice_record is not None:
        issues = [
            {
                "id": issue.id,
                "code": issue.code,
                "severity": issue.severity,
                "field_name": issue.field_name,
                "message": issue.message,
                "requires_review": issue.requires_review,
            }
            for issue in invoice_record.validation_issues
        ]

    return {
        "document": document_summary(
            document,
            latest_attempt,
        ),
        "result": (
            {
                "invoice_record_id": invoice_record.id,
                "extraction": invoice_record.extraction_data,
                "validation_issues": issues,
                "extracted_text": latest_attempt.extracted_text,
            }
            if invoice_record
            else None
        ),
    }


@app.get("/api/documents/search")
def search_documents(
    q: str | None = None,
    mode: str = "keyword",
    status: str | None = None,
    supplier: str | None = None,
    invoice_number: str | None = None,
    limit: int = 50,
    offset: int = 0,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Search documents by keyword, semantic similarity, or a hybrid score."""

    if limit < 1 or limit > 200:
        raise HTTPException(
            status_code=400,
            detail="Limit must be between 1 and 200.",
        )

    if offset < 0:
        raise HTTPException(
            status_code=400,
            detail="Offset cannot be negative.",
        )

    if q is not None and len(q) > MAX_SEARCH_QUERY_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"Query is limited to {MAX_SEARCH_QUERY_CHARS} characters.",
        )

    normalized_mode = mode.strip().lower()
    if normalized_mode not in {"keyword", "semantic", "hybrid"}:
        raise HTTPException(
            status_code=400,
            detail="Search mode must be keyword, semantic, or hybrid.",
        )

    if normalized_mode in {"semantic", "hybrid"}:
        if not q or not q.strip():
            raise HTTPException(
                status_code=400,
                detail="A non-empty search query is required for semantic and hybrid search.",
            )

        try:
            semantic_search_service.index_missing_attempts(
                session,
                status=status,
                supplier=supplier,
                invoice_number=invoice_number,
            )
            ranked_results = semantic_search_service.search_documents(
                session,
                query=q.strip(),
                mode=normalized_mode,
                status=status,
                supplier=supplier,
                invoice_number=invoice_number,
            )
            session.flush()
        except Exception as exc:
            session.rollback()
            raise HTTPException(
                status_code=503,
                detail=(
                    "Semantic search is unavailable. Confirm that FastEmbed is "
                    "installed and its local embedding model is accessible."
                ),
            ) from exc

        total = len(ranked_results)
        page = ranked_results[offset : offset + limit]

        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "mode": normalized_mode,
            "documents": [
                {
                    **document_summary(
                        document,
                        get_latest_attempt(session, document.id),
                    ),
                    "search_score": round(score, 6),
                }
                for document, score in page
            ],
        }

    statement = (
        select(DocumentRecord)
        .outerjoin(
            ProcessingAttempt,
            ProcessingAttempt.document_id == DocumentRecord.id,
        )
        .outerjoin(
            InvoiceRecord,
            InvoiceRecord.attempt_id == ProcessingAttempt.id,
        )
    )

    if status:
        statement = statement.where(
            DocumentRecord.status == status
        )

    if supplier:
        statement = statement.where(
            InvoiceRecord.supplier_name.ilike(
                f"%{supplier.strip()}%"
            )
        )

    if invoice_number:
        statement = statement.where(
            InvoiceRecord.invoice_number.ilike(
                f"%{invoice_number.strip()}%"
            )
        )

    if q and q.strip():
        term = f"%{q.strip()}%"

        statement = statement.where(
            or_(
                DocumentRecord.filename.ilike(term),
                ProcessingAttempt.extracted_text.ilike(term),
                InvoiceRecord.supplier_name.ilike(term),
                InvoiceRecord.customer_name.ilike(term),
                InvoiceRecord.invoice_number.ilike(term),
            )
        )

    statement = (
        statement
        .distinct()
        .order_by(DocumentRecord.created_at.desc())
    )

    total_statement = select(
        statement.order_by(None).subquery()
    )

    total = len(
        session.execute(total_statement).all()
    )

    documents = session.scalars(
        statement.offset(offset).limit(limit)
    ).all()

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "mode": "keyword",
        "documents": [
            document_summary(
                document,
                get_latest_attempt(session, document.id),
            )
            for document in documents
        ],
    }


@app.patch("/api/documents/{document_id}/corrections")
def correct_invoice(
    document_id: int,
    correction: InvoiceCorrectionRequest,
    session: Session = Depends(get_db),
) -> dict[str, Any]:

    document = get_document_or_404(
        session,
        document_id,
    )

    latest_attempt = get_latest_attempt(
        session,
        document_id,
    )

    if latest_attempt is None:
        raise HTTPException(
            status_code=409,
            detail="The document has no completed processing attempt.",
        )

    invoice_record = session.scalars(
        select(InvoiceRecord).where(
            InvoiceRecord.attempt_id == latest_attempt.id
        )
    ).first()

    if invoice_record is None:
        raise HTTPException(
            status_code=409,
            detail="No extracted invoice is available to correct.",
        )

    updates = correction.model_dump(
        exclude_unset=True,
        mode="python",
    )

    if not updates:
        raise HTTPException(
            status_code=400,
            detail="At least one correction field is required.",
        )

    try:
        extraction = InvoiceExtractionResult.model_validate(
            invoice_record.extraction_data
        )

        current_invoice = extraction.invoice.model_dump(
            mode="python"
        )

        current_invoice.update(updates)

        corrected_invoice = InvoiceData.model_validate(
            current_invoice
        )

    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid correction data: {exc}",
        ) from exc

    # Monetary totals are stored with two decimals (200.5 -> 200.50).
    for amount_field in ("subtotal", "tax", "total"):
        amount = getattr(corrected_invoice, amount_field)

        if isinstance(amount, Decimal) and amount.is_finite():
            setattr(
                corrected_invoice,
                amount_field,
                amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            )

    evidence = list(extraction.evidence)

    for field_name, value in updates.items():
        evidence.append(
            FieldEvidence(
                field_name=field_name,
                source_text=(
                    "Manually corrected through the DocuLedger API."
                ),
                confidence=1.0,
                extraction_method="manual",
            )
        )

    required_fields = (
        "invoice_number",
        "invoice_date",
        "supplier_name",
        "customer_name",
        "subtotal",
        "tax",
        "total",
        "currency",
        "line_items",
    )

    missing_fields = []

    for field_name in required_fields:
        value = getattr(corrected_invoice, field_name)

        if (
            value is None
            or (isinstance(value, str) and not value.strip())
            or (field_name == "line_items" and not value)
        ):
            missing_fields.append(field_name)

    uncertain_fields = [
        field_name
        for field_name in extraction.uncertain_fields
        if field_name not in updates
    ]

    corrected_extraction = extraction.model_copy(
        update={
            "invoice": corrected_invoice,
            "evidence": evidence,
            "missing_fields": missing_fields,
            "uncertain_fields": uncertain_fields,
        }
    )

    validation_result = validator.validate(
        corrected_extraction
    )

    invoice_record.invoice_number = corrected_invoice.invoice_number
    invoice_record.invoice_number_key = (
        repository.normalize_invoice_number(
            corrected_invoice.invoice_number
        )
    )
    invoice_record.invoice_date = corrected_invoice.invoice_date
    invoice_record.supplier_name = corrected_invoice.supplier_name
    invoice_record.supplier_key = repository.normalize_supplier(
        corrected_invoice.supplier_name
    )
    invoice_record.customer_name = corrected_invoice.customer_name
    invoice_record.subtotal = corrected_invoice.subtotal
    invoice_record.tax = corrected_invoice.tax
    invoice_record.total = corrected_invoice.total
    invoice_record.currency = corrected_invoice.currency
    invoice_record.line_items = [
        item.model_dump(mode="json")
        for item in corrected_invoice.line_items
    ]
    invoice_record.extraction_data = (
        corrected_extraction.model_dump(mode="json")
    )

    invoice_record.validation_issues.clear()

    for issue in validation_result.issues:
        invoice_record.validation_issues.append(
            ValidationIssueRecord(
                code=issue.code,
                severity=issue.severity,
                field_name=issue.field_name,
                message=issue.message,
                requires_review=issue.requires_review,
            )
        )

    duplicate_invoices = repository.find_duplicate_invoices(
        session,
        invoice_record.id,
    )

    has_duplicate = any(
        item.document_id != document_id
        for item in duplicate_invoices
    )

    document.status = (
        "needs_review"
        if validation_result.requires_review or has_duplicate
        else "completed"
    )

    session.commit()

    return {
        "document_id": document_id,
        "invoice_record_id": invoice_record.id,
        "status": document.status,
        "corrected_fields": list(updates.keys()),
        "extraction": corrected_extraction.model_dump(mode="json"),
        "validation": validation_result.model_dump(mode="json"),
        "duplicate_invoice_detected": has_duplicate,
    }


@app.post("/api/documents/{document_id}/reprocess", status_code=202)
def reprocess_document(
    document_id: int,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_db),
) -> dict[str, Any]:

    document = get_document_or_404(
        session,
        document_id,
    )

    if document.status == "processing":
        raise HTTPException(
            status_code=409,
            detail="This document is already processing.",
        )

    if not document.storage_path:
        raise HTTPException(
            status_code=409,
            detail="The original uploaded file is unavailable.",
        )

    try:
        storage.read(document.storage_path)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc

    document.status = "queued"
    session.commit()

    background_tasks.add_task(
        process_document_background,
        document_id,
    )

    return {
        "document_id": document_id,
        "status": "queued",
        "message": "Document reprocessing has been scheduled.",
    }
