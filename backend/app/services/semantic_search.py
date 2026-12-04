
from __future__ import annotations

import math
import re
from threading import Lock
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models import (
    DocumentEmbedding,
    DocumentRecord,
    InvoiceRecord,
    ProcessingAttempt,
)


DEFAULT_MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MAX_CHUNK_TOKENS = 110
HYBRID_LEXICAL_BOOST = 0.08


class SemanticSearchService:
    """
    Local multilingual semantic search backed by FastEmbed.

    The embedding model is loaded lazily so keyword search and ordinary
    document processing do not require the model to be available.
    """

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL_NAME,
        embedder: Any | None = None,
    ) -> None:
        self.model_name = model_name
        self._embedder = embedder
        self._embedder_lock = Lock()

    def _get_embedder(self) -> Any:
        if self._embedder is not None:
            return self._embedder

        with self._embedder_lock:
            if self._embedder is None:
                try:
                    from fastembed import TextEmbedding
                except ImportError as exc:
                    raise RuntimeError(
                        "FastEmbed is not installed. Install the backend requirements."
                    ) from exc

                self._embedder = TextEmbedding(model_name=self.model_name)

        return self._embedder

    @staticmethod
    def _token_count(embedder: Any, text: str) -> int:
        return int(embedder.token_count(text))

    def chunk_text(
        self,
        text: str,
        max_tokens: int = MAX_CHUNK_TOKENS,
    ) -> list[str]:
        """Split extracted text into model-sized chunks using the model tokenizer."""

        normalized = re.sub(r"\r\n?", "\n", text or "").strip()
        if not normalized:
            return []

        embedder = self._get_embedder()
        segments = [
            part.strip()
            for part in re.split(r"(?<=[.!?ã€‚ï¼ï¼Ÿ])\s+|\n+", normalized)
            if part.strip()
        ]

        chunks: list[str] = []
        current = ""

        def flush() -> None:
            nonlocal current
            if current.strip():
                chunks.append(current.strip())
            current = ""

        for segment in segments:
            candidate = f"{current} {segment}".strip()

            if self._token_count(embedder, candidate) <= max_tokens:
                current = candidate
                continue

            flush()

            if self._token_count(embedder, segment) <= max_tokens:
                current = segment
                continue

            # A single paragraph/sentence may itself exceed the model limit.
            # Split it at whitespace boundaries, preserving all source words.
            for word in segment.split():
                if self._token_count(embedder, word) > max_tokens:
                    flush()
                    # Extremely long unbroken strings can exceed the tokenizer
                    # limit on their own. Split those strings by character while
                    # still checking the actual model tokenizer.
                    remaining = word
                    while remaining:
                        low = 1
                        high = len(remaining)
                        best_length = 0

                        while low <= high:
                            middle = (low + high) // 2
                            if self._token_count(
                                embedder, remaining[:middle]
                            ) <= max_tokens:
                                best_length = middle
                                low = middle + 1
                            else:
                                high = middle - 1

                        if best_length == 0:
                            best_length = 1

                        chunks.append(remaining[:best_length])
                        remaining = remaining[best_length:]
                    continue

                candidate = f"{current} {word}".strip()
                if self._token_count(embedder, candidate) <= max_tokens:
                    current = candidate
                else:
                    flush()
                    current = word

        flush()
        return chunks

    @staticmethod
    def _normalize_vector(vector: Any) -> list[float]:
        values = [float(value) for value in vector]
        if not values or not all(math.isfinite(value) for value in values):
            raise ValueError("The embedding model returned an invalid vector.")
        return values

    def index_attempt(
        self,
        session: Session,
        attempt: ProcessingAttempt,
    ) -> int:
        """Create and persist embeddings for one completed processing attempt."""

        if attempt.status != "completed" or not attempt.extracted_text:
            return 0

        existing_count = session.scalar(
            select(func.count(DocumentEmbedding.id)).where(
                DocumentEmbedding.attempt_id == attempt.id
            )
        )
        if existing_count:
            return int(existing_count)

        chunks = self.chunk_text(attempt.extracted_text)
        if not chunks:
            return 0

        embedder = self._get_embedder()
        vectors = list(embedder.passage_embed(chunks))

        if len(vectors) != len(chunks):
            raise RuntimeError(
                "The embedding model returned a different number of vectors than text chunks."
            )

        for chunk_index, (chunk, vector) in enumerate(zip(chunks, vectors)):
            session.add(
                DocumentEmbedding(
                    attempt_id=attempt.id,
                    chunk_index=chunk_index,
                    chunk_text=chunk,
                    embedding=self._normalize_vector(vector),
                    model_name=self.model_name,
                )
            )

        session.flush()
        return len(chunks)

    def _latest_completed_attempts_statement(
        self,
        status: str | None = None,
        supplier: str | None = None,
        invoice_number: str | None = None,
    ):
        latest_attempt_number = (
            select(func.max(ProcessingAttempt.attempt_number))
            .where(ProcessingAttempt.document_id == DocumentRecord.id)
            .correlate(DocumentRecord)
            .scalar_subquery()
        )

        statement = (
            select(ProcessingAttempt)
            .join(
                DocumentRecord,
                DocumentRecord.id == ProcessingAttempt.document_id,
            )
            .outerjoin(
                InvoiceRecord,
                InvoiceRecord.attempt_id == ProcessingAttempt.id,
            )
            .where(
                ProcessingAttempt.attempt_number == latest_attempt_number,
                ProcessingAttempt.status == "completed",
                DocumentRecord.status.in_(["completed", "needs_review"]),
            )
        )

        if status:
            statement = statement.where(DocumentRecord.status == status)

        if supplier:
            statement = statement.where(
                InvoiceRecord.supplier_name.ilike(f"%{supplier.strip()}%")
            )

        if invoice_number:
            statement = statement.where(
                InvoiceRecord.invoice_number.ilike(
                    f"%{invoice_number.strip()}%"
                )
            )

        return statement

    def index_missing_attempts(
        self,
        session: Session,
        status: str | None = None,
        supplier: str | None = None,
        invoice_number: str | None = None,
    ) -> int:
        """
        Backfill completed latest attempts that predate semantic indexing.

        Existing indexed attempts are left unchanged. New processing attempts
        receive independent vectors, so stale attempt vectors are not searched.
        """

        attempts = session.scalars(
            self._latest_completed_attempts_statement(
                status=status,
                supplier=supplier,
                invoice_number=invoice_number,
            )
        ).all()

        indexed_chunks = 0
        for attempt in attempts:
            existing_count = session.scalar(
                select(func.count(DocumentEmbedding.id)).where(
                    DocumentEmbedding.attempt_id == attempt.id
                )
            )
            if not existing_count and attempt.extracted_text:
                indexed_chunks += self.index_attempt(session, attempt)

        return indexed_chunks

    @staticmethod
    def _cosine_similarity(left: list[float], right: list[float]) -> float:
        if len(left) != len(right):
            raise ValueError("Stored and query embedding dimensions do not match.")

        dot = sum(a * b for a, b in zip(left, right))
        left_norm = math.sqrt(sum(value * value for value in left))
        right_norm = math.sqrt(sum(value * value for value in right))

        if left_norm == 0 or right_norm == 0:
            return 0.0

        return dot / (left_norm * right_norm)

    def search_documents(
        self,
        session: Session,
        query: str,
        mode: str = "semantic",
        status: str | None = None,
        supplier: str | None = None,
        invoice_number: str | None = None,
    ) -> list[tuple[DocumentRecord, float]]:
        """Rank documents by their best matching latest-attempt text chunk."""

        normalized_query = query.strip()
        if not normalized_query:
            return []

        if mode not in {"semantic", "hybrid"}:
            raise ValueError("Search mode must be semantic or hybrid.")

        embedder = self._get_embedder()
        query_vectors = list(embedder.query_embed(normalized_query))
        if not query_vectors:
            return []

        query_vector = self._normalize_vector(query_vectors[0])

        latest_attempt_number = (
            select(func.max(ProcessingAttempt.attempt_number))
            .where(ProcessingAttempt.document_id == DocumentRecord.id)
            .correlate(DocumentRecord)
            .scalar_subquery()
        )

        statement = (
            select(
                DocumentEmbedding,
                DocumentRecord,
                ProcessingAttempt,
                InvoiceRecord,
            )
            .join(
                ProcessingAttempt,
                ProcessingAttempt.id == DocumentEmbedding.attempt_id,
            )
            .join(
                DocumentRecord,
                DocumentRecord.id == ProcessingAttempt.document_id,
            )
            .outerjoin(
                InvoiceRecord,
                InvoiceRecord.attempt_id == ProcessingAttempt.id,
            )
            .where(
                ProcessingAttempt.attempt_number == latest_attempt_number,
                ProcessingAttempt.status == "completed",
                DocumentRecord.status.in_(["completed", "needs_review"]),
            )
        )

        if status:
            statement = statement.where(DocumentRecord.status == status)

        if supplier:
            statement = statement.where(
                InvoiceRecord.supplier_name.ilike(f"%{supplier.strip()}%")
            )

        if invoice_number:
            statement = statement.where(
                InvoiceRecord.invoice_number.ilike(
                    f"%{invoice_number.strip()}%"
                )
            )

        rows = session.execute(statement).all()
        ranked: dict[int, tuple[DocumentRecord, float, str, str]] = {}

        for embedding_record, document, attempt, invoice in rows:
            similarity = self._cosine_similarity(
                embedding_record.embedding,
                query_vector,
            )

            existing = ranked.get(document.id)
            if existing is None or similarity > existing[1]:
                lexical_fields = [
                    document.filename or "",
                    attempt.extracted_text or "",
                    (invoice.supplier_name or "") if invoice else "",
                    (invoice.customer_name or "") if invoice else "",
                    (invoice.invoice_number or "") if invoice else "",
                ]
                lexical_text = " ".join(lexical_fields).casefold()

                ranked[document.id] = (
                    document,
                    similarity,
                    lexical_text,
                    document.created_at.isoformat() if document.created_at else "",
                )

        results: list[tuple[DocumentRecord, float]] = []
        query_folded = normalized_query.casefold()

        for document, similarity, lexical_text, _created_at in ranked.values():
            score = similarity
            if mode == "hybrid" and query_folded in lexical_text:
                score += HYBRID_LEXICAL_BOOST
            results.append((document, score))

        results.sort(
            key=lambda item: (
                item[1],
                item[0].created_at.isoformat() if item[0].created_at else "",
            ),
            reverse=True,
        )
        return results
