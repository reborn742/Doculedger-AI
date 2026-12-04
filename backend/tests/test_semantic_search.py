from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.database.models import (
    Base,
    DocumentEmbedding,
    DocumentRecord,
    ProcessingAttempt,
)
from app.services.semantic_search import SemanticSearchService


class FakeEmbedder:
    """Small deterministic embedder for unit tests; never downloads a model."""

    @staticmethod
    def token_count(text: str) -> int:
        return len(text.split())

    @staticmethod
    def _vector(text: str) -> list[float]:
        lowered = text.casefold()
        if "electric" in lowered or "power" in lowered:
            return [1.0, 0.0]
        if "payment" in lowered or "transfer" in lowered:
            return [0.0, 1.0]
        return [0.7, 0.7]

    def passage_embed(self, texts):
        return [self._vector(text) for text in texts]

    def query_embed(self, query):
        return [self._vector(query)]


def make_session() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    from sqlalchemy.orm import sessionmaker

    return sessionmaker(bind=engine, expire_on_commit=False)()


def add_completed_attempt(
    session: Session,
    filename: str,
    extracted_text: str,
    attempt_number: int = 1,
) -> ProcessingAttempt:
    document = DocumentRecord(
        filename=filename,
        file_sha256=(str(attempt_number) + filename).encode().hex()[:64].ljust(64, "0"),
        file_size=len(extracted_text),
        mime_type="application/pdf",
        storage_path=f"documents/{filename}",
        status="completed",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    session.add(document)
    session.flush()

    attempt = ProcessingAttempt(
        document_id=document.id,
        attempt_number=attempt_number,
        status="completed",
        extracted_text=extracted_text,
    )
    session.add(attempt)
    session.flush()
    return attempt


def test_chunk_text_uses_token_limit_and_preserves_source_words():
    service = SemanticSearchService(embedder=FakeEmbedder())
    text = " ".join(f"word{i}" for i in range(250))

    chunks = service.chunk_text(text, max_tokens=40)

    assert len(chunks) > 1
    assert all(FakeEmbedder.token_count(chunk) <= 40 for chunk in chunks)
    assert " ".join(chunks).split() == text.split()


def test_index_attempt_persists_vectors_and_is_idempotent():
    session = make_session()
    try:
        attempt = add_completed_attempt(
            session,
            "power-invoice.pdf",
            "Electric power supply invoice. Grid maintenance service.",
        )
        service = SemanticSearchService(embedder=FakeEmbedder())

        first_count = service.index_attempt(session, attempt)
        session.commit()
        second_count = service.index_attempt(session, attempt)

        stored_count = session.scalar(
            select(func.count(DocumentEmbedding.id)).where(
                DocumentEmbedding.attempt_id == attempt.id
            )
        )

        assert first_count == 1
        assert second_count == 1
        assert stored_count == 1
    finally:
        session.close()


def test_semantic_search_ranks_relevant_document_and_ignores_old_attempts():
    session = make_session()
    try:
        reprocessed_document = DocumentRecord(
            filename="reprocessed.pdf",
            file_sha256="b" * 64,
            file_size=80,
            status="completed",
        )
        session.add(reprocessed_document)
        session.flush()

        old_attempt = ProcessingAttempt(
            document_id=reprocessed_document.id,
            attempt_number=1,
            status="completed",
            extracted_text="Electric power supply invoice.",
        )
        latest_attempt = ProcessingAttempt(
            document_id=reprocessed_document.id,
            attempt_number=2,
            status="completed",
            extracted_text="Customer payment and bank transfer processing.",
        )
        session.add_all([old_attempt, latest_attempt])

        power_attempt = add_completed_attempt(
            session,
            "power-invoice.pdf",
            "Electric power supply and transformer maintenance.",
        )
        session.flush()

        service = SemanticSearchService(embedder=FakeEmbedder())
        service.index_attempt(session, old_attempt)
        service.index_attempt(session, latest_attempt)
        service.index_attempt(session, power_attempt)
        session.commit()

        results = service.search_documents(
            session,
            query="electric power",
            mode="semantic",
        )

        assert len(results) == 2
        assert results[0][0].filename == "power-invoice.pdf"
        reprocessed_result = next(
            item for item in results if item[0].filename == "reprocessed.pdf"
        )
        assert reprocessed_result[1] == 0.0
    finally:
        session.close()


def test_index_missing_attempts_backfills_only_latest_completed_attempt():
    session = make_session()
    try:
        document = DocumentRecord(
            filename="reprocessed.pdf",
            file_sha256="c" * 64,
            file_size=80,
            status="completed",
        )
        session.add(document)
        session.flush()

        old_attempt = ProcessingAttempt(
            document_id=document.id,
            attempt_number=1,
            status="completed",
            extracted_text="Old electric power invoice.",
        )
        latest_attempt = ProcessingAttempt(
            document_id=document.id,
            attempt_number=2,
            status="completed",
            extracted_text="Latest payment transfer invoice.",
        )
        session.add_all([old_attempt, latest_attempt])
        session.flush()

        service = SemanticSearchService(embedder=FakeEmbedder())
        indexed = service.index_missing_attempts(session)
        session.commit()

        indexed_attempt_ids = set(
            session.scalars(
                select(DocumentEmbedding.attempt_id).distinct()
            ).all()
        )

        assert indexed > 0
        assert indexed_attempt_ids == {latest_attempt.id}
    finally:
        session.close()


def test_indexing_skips_non_completed_attempts():
    session = make_session()
    try:
        document = DocumentRecord(
            filename="queued.pdf",
            file_sha256="a" * 64,
            file_size=10,
            status="queued",
        )
        session.add(document)
        session.flush()
        attempt = ProcessingAttempt(
            document_id=document.id,
            attempt_number=1,
            status="processing",
            extracted_text="Electric power invoice.",
        )
        session.add(attempt)
        session.flush()

        service = SemanticSearchService(embedder=FakeEmbedder())

        assert service.index_attempt(session, attempt) == 0
        assert session.scalar(select(func.count(DocumentEmbedding.id))) == 0
    finally:
        session.close()
