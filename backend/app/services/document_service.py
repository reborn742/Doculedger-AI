
from __future__ import annotations

import json
import mimetypes
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.database.models import DocumentRecord
from app.database.repository import DocumentRepository
from app.extraction.invoice_extractor import InvoiceExtractor
from app.extraction.hybrid_extractor import HybridInvoiceExtractor
from app.processors.document_processor import DocumentProcessor
from app.processors.spreadsheet_processor import SpreadsheetProcessor
from app.validation.invoice_validator import InvoiceValidator


DOCUMENT_EXTENSIONS = {
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".tif",
    ".tiff",
}

SPREADSHEET_EXTENSIONS = {
    ".xlsx",
    ".xls",
    ".csv",
}

SUPPORTED_EXTENSIONS = DOCUMENT_EXTENSIONS | SPREADSHEET_EXTENSIONS


@dataclass
class DocumentServiceResult:
    """Result returned by document upload and reprocessing."""

    status: str
    document_id: int | None = None
    attempt_id: int | None = None
    attempt_number: int | None = None
    invoice_record_id: int | None = None
    duplicate_document_id: int | None = None
    filename: str | None = None

    extraction: Any | None = None
    validation: Any | None = None
    extracted_text: str | None = None

    document_processing: Any | None = None
    spreadsheet_processing: Any | None = None

    processing_result: dict[str, Any] = field(default_factory=dict)

    duplicate_document_ids: list[int] = field(default_factory=list)
    duplicate_invoice_ids: list[int] = field(default_factory=list)

    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation."""

        def serialize(value: Any) -> Any:
            if value is None:
                return None

            if hasattr(value, "to_dict"):
                return value.to_dict()

            if hasattr(value, "model_dump"):
                return value.model_dump(mode="json")

            if isinstance(value, dict):
                return {
                    key: serialize(item)
                    for key, item in value.items()
                }

            if isinstance(value, (list, tuple)):
                return [serialize(item) for item in value]

            return value

        return {
            "status": self.status,
            "document_id": self.document_id,
            "attempt_id": self.attempt_id,
            "attempt_number": self.attempt_number,
            "invoice_record_id": self.invoice_record_id,
            "duplicate_document_id": self.duplicate_document_id,
            "filename": self.filename,
            "extraction": serialize(self.extraction),
            "validation": serialize(self.validation),
            "extracted_text": self.extracted_text,
            "document_processing": serialize(
                self.document_processing
            ),
            "spreadsheet_processing": serialize(
                self.spreadsheet_processing
            ),
            "processing_result": serialize(
                self.processing_result
            ),
            "duplicate_document_ids": self.duplicate_document_ids,
            "duplicate_invoice_ids": self.duplicate_invoice_ids,
            "errors": self.errors,
        }


class DocumentService:
    """
    Coordinates document ingestion, extraction, validation and persistence.

    Supports PDF, JPG, JPEG, PNG, TIFF, XLSX, XLS and CSV.

    The caller is responsible for committing or rolling back
    the SQLAlchemy session.
    """

    def __init__(
        self,
        repository: DocumentRepository | None = None,
        document_processor: DocumentProcessor | None = None,
        spreadsheet_processor: SpreadsheetProcessor | None = None,
        invoice_extractor: InvoiceExtractor | None = None,
        invoice_validator: InvoiceValidator | None = None,
    ) -> None:
        self.repository = repository or DocumentRepository()

        self.document_processor = (
            document_processor or DocumentProcessor()
        )

        self.spreadsheet_processor = (
            spreadsheet_processor or SpreadsheetProcessor()
        )

        self.invoice_extractor = (
            invoice_extractor or HybridInvoiceExtractor()
        )

        self.invoice_validator = (
            invoice_validator or InvoiceValidator()
        )

    # ---------------------------------------------------------
    # Public interfaces
    # ---------------------------------------------------------

    def upload(
        self,
        session: Session,
        filename: str,
        file_bytes: bytes,
        mime_type: str | None = None,
    ) -> DocumentServiceResult:
        return self.process_upload(
            session=session,
            filename=filename,
            file_bytes=file_bytes,
            mime_type=mime_type,
        )

    def register_upload(
        self,
        session: Session,
        filename: str,
        file_bytes: bytes,
        storage_path: str,
        mime_type: str | None = None,
    ) -> DocumentServiceResult:
        """
        Register an uploaded file without processing it.

        This interface is intended for asynchronous API uploads.
        The API stores the original file before calling this method.
        """

        safe_filename = self._safe_filename(filename)

        self._validate_file_bytes(file_bytes)
        self._validate_extension(safe_filename)

        if not storage_path or not storage_path.strip():
            raise ValueError("A storage path is required.")

        file_hash = self.repository.calculate_sha256(file_bytes)

        duplicates = self.repository.find_duplicate_files(
            session=session,
            file_sha256=file_hash,
        )

        if duplicates:
            duplicate_ids = [
                record.id for record in duplicates
            ]

            return DocumentServiceResult(
                status="duplicate_file",
                filename=safe_filename,
                duplicate_document_id=duplicate_ids[0],
                duplicate_document_ids=duplicate_ids,
                errors=[
                    "This file has already been uploaded."
                ],
                processing_result={
                    "success": False,
                    "duplicate": True,
                },
            )

        resolved_mime_type = (
            mime_type
            or mimetypes.guess_type(safe_filename)[0]
        )

        document = self.repository.create_document(
            session=session,
            filename=safe_filename,
            file_sha256=file_hash,
            file_size=len(file_bytes),
            mime_type=resolved_mime_type,
            storage_path=storage_path,
        )

        return DocumentServiceResult(
            status="queued",
            document_id=document.id,
            filename=safe_filename,
            processing_result={
                "success": True,
                "queued": True,
            },
        )

    def reprocess(
        self,
        session: Session,
        document_id: int,
        file_bytes: bytes,
    ) -> DocumentServiceResult:
        return self.reprocess_document(
            session=session,
            document_id=document_id,
            file_bytes=file_bytes,
        )

    def process_registered_document(
        self,
        session: Session,
        document_id: int,
        file_bytes: bytes,
    ) -> DocumentServiceResult:
        """
        Process a previously registered document.

        The supplied bytes must match the original upload exactly.
        This method is intended to be called by a background worker
        using its own database session.
        """

        self._validate_file_bytes(file_bytes)

        document = session.get(
            DocumentRecord,
            document_id,
        )

        if document is None:
            raise ValueError(
                f"Document with ID {document_id} does not exist."
            )

        supplied_hash = self.repository.calculate_sha256(
            file_bytes
        )

        if supplied_hash.lower() != document.file_sha256.lower():
            raise ValueError(
                "The supplied file does not match the original upload."
            )

        return self._process_existing_document(
            session=session,
            document=document,
            filename=document.filename,
            file_bytes=file_bytes,
        )

    # ---------------------------------------------------------
    # Input validation
    # ---------------------------------------------------------

    @staticmethod
    def _safe_filename(filename: str) -> str:
        if not isinstance(filename, str) or not filename.strip():
            raise ValueError("A valid filename is required.")

        safe_filename = (
            filename.replace("\\", "/").split("/")[-1].strip()
        )

        if not safe_filename or safe_filename in {".", ".."}:
            raise ValueError("Invalid filename.")

        if len(safe_filename) > 255:
            raise ValueError(
                "Filename must not exceed 255 characters."
            )

        return safe_filename

    @staticmethod
    def _validate_file_bytes(file_bytes: bytes) -> None:
        if not isinstance(file_bytes, bytes):
            raise TypeError(
                "File content must be provided as bytes."
            )

        if not file_bytes:
            raise ValueError("The uploaded file is empty.")

    @staticmethod
    def _validate_extension(filename: str) -> str:
        extension = Path(filename).suffix.lower()

        if extension not in SUPPORTED_EXTENSIONS:
            raise ValueError(
                "Unsupported file format: "
                f"{extension or '(no extension)'}"
            )

        return extension

    # ---------------------------------------------------------
    # Processor serialization
    # ---------------------------------------------------------

    @staticmethod
    def _serialize_processor_result(
        result: Any,
    ) -> dict[str, Any]:
        if result is None:
            return {}

        if hasattr(result, "to_dict"):
            return result.to_dict()

        if hasattr(result, "model_dump"):
            return result.model_dump(mode="json")

        if isinstance(result, dict):
            return result

        return {
            "success": bool(
                getattr(result, "success", False)
            )
        }

    # ---------------------------------------------------------
    # Spreadsheet representations
    # ---------------------------------------------------------

    @staticmethod
    def _get_row_values(
        row: Any,
        columns: list[str],
    ) -> dict[str, Any]:
        values = getattr(row, "values", {})

        if isinstance(values, dict):
            return values

        if isinstance(values, (list, tuple)):
            return {
                (
                    columns[index]
                    if index < len(columns)
                    else f"Column {index + 1}"
                ): value
                for index, value in enumerate(values)
            }

        return {}

    @classmethod
    def _spreadsheet_to_structured_text(
        cls,
        spreadsheet_result: Any,
        filename: str,
    ) -> str:
        """
        Produce JSON text for database persistence.

        CSV is represented as a logical sheet named CSV.
        Excel worksheet names are preserved.
        """

        extension = Path(filename).suffix.lower()
        serialized_sheets: list[dict[str, Any]] = []

        for sheet in getattr(
            spreadsheet_result,
            "sheets",
            [],
        ):
            original_name = getattr(sheet, "name", "Sheet")

            sheet_name = (
                "CSV"
                if extension == ".csv"
                else original_name
            )

            columns = list(
                getattr(sheet, "columns", [])
            )

            serialized_rows = []

            for row in getattr(sheet, "rows", []):
                row_values = cls._get_row_values(
                    row,
                    columns,
                )

                serialized_rows.append(
                    {
                        "row_number": getattr(
                            row,
                            "row_number",
                            None,
                        ),
                        "values": row_values,
                    }
                )

            serialized_sheets.append(
                {
                    "sheet_name": sheet_name,
                    "columns": columns,
                    "rows": serialized_rows,
                    "blank_rows_skipped": getattr(
                        sheet,
                        "blank_rows_skipped",
                        0,
                    ),
                }
            )

        structured_content = {
            "filename": filename,
            "document_type": "spreadsheet",
            "success": bool(
                getattr(
                    spreadsheet_result,
                    "success",
                    False,
                )
            ),
            "sheet_count": len(serialized_sheets),
            "total_rows": getattr(
                spreadsheet_result,
                "total_rows",
                0,
            ),
            "sheets": serialized_sheets,
        }

        return json.dumps(
            structured_content,
            ensure_ascii=False,
            indent=2,
            default=str,
        )

    @staticmethod
    def _normalize_label(value: Any) -> str:
        return " ".join(str(value).strip().lower().split())

    @classmethod
    def _is_key_value_header(
        cls,
        columns: list[str],
        aliases: dict[str, str],
    ) -> bool:
        """True when the 'header' row is really the first label/value pair."""

        if len(columns) < 2:
            return False

        first = cls._normalize_label(columns[0])
        second = str(columns[1]).strip()

        return (
            first in aliases
            and cls._normalize_label(second) not in aliases
            and any(char.isdigit() for char in second)
        )

    @classmethod
    def _grid_to_lines(
        cls,
        sheet: Any,
        columns: list[str],
        aliases: dict[str, str],
        include_header_pair: bool,
    ) -> list[str]:
        """Turn label/value grids into invoice-like text lines."""

        lines: list[str] = []

        if include_header_pair:
            key = aliases.get(cls._normalize_label(columns[0]), str(columns[0]))
            lines.append(f"{key}: {columns[1]}")

        for row in getattr(sheet, "rows", []):
            values = cls._get_row_values(row, columns)
            cells = [
                str(values.get(column, "")).strip()
                for column in columns
            ]
            cells = [cell for cell in cells if cell]

            if len(cells) == 2:
                key = aliases.get(cls._normalize_label(cells[0]), cells[0])
                lines.append(f"{key}: {cells[1]}")
            elif len(cells) >= 3:
                lines.append(" ".join(cells))

        return lines

    @classmethod
    def _spreadsheet_to_extraction_text(
        cls,
        spreadsheet_result: Any,
    ) -> str:
        """
        Convert spreadsheet rows into labelled text for invoice extraction.

        This is deliberately separate from the JSON representation
        persisted in the processing attempt.
        """

        label_aliases = {
            "invoice number": "Invoice Number",
            "invoice no": "Invoice Number",
            "invoice no.": "Invoice Number",
            "invoice #": "Invoice Number",
            "invoice id": "Invoice Number",
            "invoice date": "Invoice Date",
            "date": "Invoice Date",
            "supplier": "Supplier",
            "supplier name": "Supplier",
            "vendor": "Supplier",
            "vendor name": "Supplier",
            "customer": "Customer",
            "customer name": "Customer",
            "bill to": "Customer",
            "subtotal": "Subtotal",
            "sub total": "Subtotal",
            "vat": "VAT",
            "tax": "Tax",
            "tax amount": "Tax",
            "grand total": "Grand Total",
            "invoice total": "Grand Total",
            "total amount": "Grand Total",
            "total": "Total",
            "currency": "Currency",
        }

        output: list[str] = []

        for sheet in getattr(
            spreadsheet_result,
            "sheets",
            [],
        ):
            columns = list(
                getattr(sheet, "columns", [])
            )

            generic_grid = bool(columns) and all(
                str(column).startswith("column_")
                and str(column)[7:].isdigit()
                for column in columns
            )
            key_value = cls._is_key_value_header(columns, label_aliases)

            if generic_grid or key_value:
                output.extend(
                    cls._grid_to_lines(
                        sheet,
                        columns,
                        label_aliases,
                        include_header_pair=key_value,
                    )
                )
                continue

            for row in getattr(sheet, "rows", []):
                values = cls._get_row_values(
                    row,
                    columns,
                )

                for column in columns:
                    value = values.get(column)

                    if value is None or not str(value).strip():
                        continue

                    normalized_column = " ".join(
                        str(column).strip().lower().split()
                    )

                    label = label_aliases.get(
                        normalized_column,
                        str(column).strip(),
                    )

                    output.append(
                        f"{label}: {value}"
                    )

                # _tabular_line_item: one text line per item row so the
                # extractor can build line items from spreadsheet exports.
                row_text = {
                    cls._normalize_label(column): str(values.get(column, "")).strip()
                    for column in columns
                }
                description = next(
                    (
                        row_text[key]
                        for key in ("description", "item", "item description", "product", "product description")
                        if row_text.get(key)
                    ),
                    "",
                )
                amount = next(
                    (
                        row_text[key]
                        for key in ("amount", "line total", "line amount", "total price")
                        if row_text.get(key)
                    ),
                    "",
                )

                if description and amount:
                    if not any(
                        line == "Description Qty Unit Price Amount" for line in output
                    ):
                        output.append("Description Qty Unit Price Amount")

                    parts = [description]
                    for key in ("quantity", "qty"):
                        if row_text.get(key):
                            parts.append(row_text[key])
                            break
                    for key in ("unit price", "price", "rate"):
                        if row_text.get(key):
                            parts.append(row_text[key])
                            break
                    parts.append(amount)
                    output.append(" ".join(parts))

        return "\n".join(output)

    # ---------------------------------------------------------
    # File processing
    # ---------------------------------------------------------

    def _process_file(
        self,
        filename: str,
        file_bytes: bytes,
    ) -> tuple[Any, Any, str, str, Any, Any]:
        """
        Process a file.

        Returns:
            document_processing,
            spreadsheet_processing,
            persisted_text,
            extraction_input_text,
            extraction,
            validation
        """

        extension = self._validate_extension(filename)
        temporary_path: Path | None = None

        try:
            with tempfile.NamedTemporaryFile(
                suffix=extension,
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                temporary_file.write(file_bytes)

            document_processing = None
            spreadsheet_processing = None

            if extension in DOCUMENT_EXTENSIONS:
                document_processing = (
                    self.document_processor.process(
                        temporary_path
                    )
                )

                if not document_processing.success:
                    errors = getattr(
                        document_processing,
                        "errors",
                        [],
                    )

                    raise ValueError(
                        "; ".join(errors)
                        or "Document processing failed."
                    )

                persisted_text = (
                    document_processing.extracted_text
                )

                extraction_input_text = persisted_text

            else:
                spreadsheet_processing = (
                    self.spreadsheet_processor.process(
                        temporary_path
                    )
                )

                if not spreadsheet_processing.success:
                    errors = getattr(
                        spreadsheet_processing,
                        "errors",
                        [],
                    )

                    raise ValueError(
                        "; ".join(errors)
                        or "Spreadsheet processing failed."
                    )

                persisted_text = (
                    self._spreadsheet_to_structured_text(
                        spreadsheet_processing,
                        filename,
                    )
                )

                extraction_input_text = (
                    self._spreadsheet_to_extraction_text(
                        spreadsheet_processing
                    )
                )

            extraction = self.invoice_extractor.extract(
                text=extraction_input_text,
                source_filename=filename,
            )

            validation = self.invoice_validator.validate(
                extraction
            )

            return (
                document_processing,
                spreadsheet_processing,
                persisted_text,
                extraction_input_text,
                extraction,
                validation,
            )

        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    # ---------------------------------------------------------
    # Synchronous upload
    # ---------------------------------------------------------

    def process_upload(
        self,
        session: Session,
        filename: str,
        file_bytes: bytes,
        mime_type: str | None = None,
    ) -> DocumentServiceResult:

        safe_filename = self._safe_filename(filename)

        self._validate_file_bytes(file_bytes)
        self._validate_extension(safe_filename)

        file_hash = self.repository.calculate_sha256(
            file_bytes
        )

        duplicates = self.repository.find_duplicate_files(
            session=session,
            file_sha256=file_hash,
        )

        if duplicates:
            duplicate_ids = [
                record.id for record in duplicates
            ]

            return DocumentServiceResult(
                status="duplicate_file",
                filename=safe_filename,
                duplicate_document_id=duplicate_ids[0],
                duplicate_document_ids=duplicate_ids,
                errors=[
                    "This file has already been uploaded."
                ],
                processing_result={
                    "success": False,
                    "duplicate": True,
                },
            )

        resolved_mime_type = (
            mime_type
            or mimetypes.guess_type(safe_filename)[0]
        )

        document = self.repository.create_document(
            session=session,
            filename=safe_filename,
            file_sha256=file_hash,
            file_size=len(file_bytes),
            mime_type=resolved_mime_type,
        )

        return self._process_existing_document(
            session=session,
            document=document,
            filename=safe_filename,
            file_bytes=file_bytes,
        )

    # ---------------------------------------------------------
    # Reprocessing
    # ---------------------------------------------------------

    def reprocess_document(
        self,
        session: Session,
        document_id: int,
        file_bytes: bytes,
    ) -> DocumentServiceResult:

        self._validate_file_bytes(file_bytes)

        document = session.get(
            DocumentRecord,
            document_id,
        )

        if document is None:
            raise ValueError(
                f"Document with ID {document_id} does not exist."
            )

        supplied_hash = self.repository.calculate_sha256(
            file_bytes
        )

        if supplied_hash.lower() != document.file_sha256.lower():
            raise ValueError(
                "The supplied file does not match the original upload."
            )

        return self._process_existing_document(
            session=session,
            document=document,
            filename=document.filename,
            file_bytes=file_bytes,
        )

    # ---------------------------------------------------------
    # Processing and persistence
    # ---------------------------------------------------------

    def _process_existing_document(
        self,
        session: Session,
        document: DocumentRecord,
        filename: str,
        file_bytes: bytes,
    ) -> DocumentServiceResult:

        attempt = self.repository.start_processing_attempt(
            session=session,
            document_id=document.id,
        )

        try:
            (
                document_processing,
                spreadsheet_processing,
                persisted_text,
                extraction_input_text,
                extraction,
                validation,
            ) = self._process_file(
                filename=filename,
                file_bytes=file_bytes,
            )

        except Exception as exc:
            error_message = (
                str(exc) or exc.__class__.__name__
            )

            self.repository.fail_processing_attempt(
                session=session,
                attempt_id=attempt.id,
                error_message=error_message,
            )

            return DocumentServiceResult(
                status="failed",
                document_id=document.id,
                attempt_id=attempt.id,
                attempt_number=attempt.attempt_number,
                filename=filename,
                errors=[error_message],
                processing_result={
                    "success": False,
                    "errors": [error_message],
                },
            )

        invoice_record = (
            self.repository.complete_processing_attempt(
                session=session,
                attempt_id=attempt.id,
                extraction=extraction,
                validation=validation,
                extracted_text=persisted_text,
            )
        )

        duplicate_invoices = (
            self.repository.find_duplicate_invoices(
                session=session,
                invoice_record_id=invoice_record.id,
            )
        )

        duplicate_invoice_ids = [
            record.id
            for record in duplicate_invoices
            if record.document_id != document.id
        ]

        requires_review = bool(
            getattr(validation, "requires_review", False)
        )

        status = (
            "needs_review"
            if requires_review or duplicate_invoice_ids
            else "completed"
        )

        if document_processing is not None:
            processor_data = self._serialize_processor_result(
                document_processing
            )
            processor_type = "document"
        else:
            processor_data = self._serialize_processor_result(
                spreadsheet_processing
            )
            processor_type = "spreadsheet"

        processing_result: dict[str, Any] = {
            "success": True,
            "document_type": processor_type,
            "extracted_text": persisted_text,
            "data": processor_data,
        }

        if spreadsheet_processing is not None:
            processing_result.update(
                {
                    "total_rows": spreadsheet_processing.total_rows,
                    "sheet_count": spreadsheet_processing.sheet_count,
                    "sheets": processor_data.get("sheets", []),
                    "extraction_input_text": extraction_input_text,
                }
            )

        if duplicate_invoice_ids:
            processing_result["duplicate_invoice_ids"] = (
                duplicate_invoice_ids
            )

        return DocumentServiceResult(
            status=status,
            document_id=document.id,
            attempt_id=attempt.id,
            attempt_number=attempt.attempt_number,
            invoice_record_id=invoice_record.id,
            filename=filename,
            extraction=extraction,
            validation=validation,
            extracted_text=persisted_text,
            document_processing=document_processing,
            spreadsheet_processing=spreadsheet_processing,
            processing_result=processing_result,
            duplicate_invoice_ids=duplicate_invoice_ids,
        )
