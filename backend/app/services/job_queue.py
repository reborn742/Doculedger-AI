"""Durable recovery worker for document processing jobs.

Uploads still start processing immediately (FastAPI BackgroundTasks) for low
latency. This worker adds durability on top, using the database as the queue:

- On startup, documents left in "processing" (server crashed/restarted) are
  put back in the queue.
- Documents stuck in "queued" longer than a grace period (their in-memory
  task was lost) are claimed atomically and processed.
- Documents that "failed" are automatically retried with exponential
  backoff, up to JOB_MAX_RETRIES times, then left as failed for manual review
  / manual reprocess.

Limits (documented honestly): single API process; for multiple workers or
horizontal scaling replace with Redis/BullMQ/Celery.

Environment:
    JOB_WORKER_ENABLED        default true
    JOB_POLL_SECONDS          default 5
    JOB_QUEUED_GRACE_SECONDS  default 30
    JOB_MAX_RETRIES           default 2
    JOB_RETRY_BACKOFF_SECONDS default 30   (doubles each retry)
"""

from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import Integer, DateTime, ForeignKey, select, update
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.database.models import Base, DocumentRecord

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class ProcessingJob(Base):
    """Retry bookkeeping for a document (one row per document)."""

    __tablename__ = "processing_jobs"

    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    retries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, nullable=False
    )


class JobWorker:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        process: Callable[[int], None],
    ) -> None:
        self.session_factory = session_factory
        self.process = process
        self.poll = float(os.getenv("JOB_POLL_SECONDS", "5"))
        self.grace = int(os.getenv("JOB_QUEUED_GRACE_SECONDS", "30"))
        self.max_retries = int(os.getenv("JOB_MAX_RETRIES", "2"))
        self.backoff = int(os.getenv("JOB_RETRY_BACKOFF_SECONDS", "30"))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------ lifecycle

    def start(self) -> None:
        self.recover_interrupted()
        self._thread = threading.Thread(target=self._loop, name="job-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception:  # noqa: BLE001
                logger.exception("Job worker iteration failed")
            self._stop.wait(self.poll)

    # ----------------------------------------------------------------- logic

    def recover_interrupted(self) -> int:
        """Requeue documents left in 'processing' by a previous run."""

        session = self.session_factory()
        try:
            result = session.execute(
                update(DocumentRecord)
                .where(DocumentRecord.status == "processing")
                .values(status="queued", updated_at=_now() - timedelta(seconds=self.grace + 1))
            )
            session.commit()
            return result.rowcount or 0
        except Exception:  # noqa: BLE001
            session.rollback()
            return 0
        finally:
            session.close()

    def run_once(self) -> int:
        """Requeue due retries, then process stale queued documents."""

        self._requeue_failed()
        processed = 0
        for document_id in self._stale_queued_ids():
            if self._claim(document_id):
                self.process(document_id)
                processed += 1
        return processed

    def _requeue_failed(self) -> None:
        session = self.session_factory()
        try:
            failed = session.scalars(
                select(DocumentRecord).where(DocumentRecord.status == "failed")
            ).all()
            for document in failed:
                job = session.get(ProcessingJob, document.id)
                retries = job.retries if job else 0
                if retries >= self.max_retries:
                    continue
                last = _aware(job.updated_at if job else document.updated_at) or _now()
                if _now() < last + timedelta(seconds=self.backoff * (2**retries)):
                    continue
                if job is None:
                    session.add(ProcessingJob(document_id=document.id, retries=1, updated_at=_now()))
                else:
                    job.retries = retries + 1
                    job.updated_at = _now()
                document.status = "queued"
                document.updated_at = _now() - timedelta(seconds=self.grace + 1)
            session.commit()
        except Exception:  # noqa: BLE001
            session.rollback()
            raise
        finally:
            session.close()

    def _stale_queued_ids(self) -> list[int]:
        session = self.session_factory()
        try:
            cutoff = _now() - timedelta(seconds=self.grace)
            rows = session.execute(
                select(DocumentRecord.id, DocumentRecord.updated_at).where(
                    DocumentRecord.status == "queued"
                )
            ).all()
            return [i for i, ts in rows if (_aware(ts) or _now()) <= cutoff]
        finally:
            session.close()

    def _claim(self, document_id: int) -> bool:
        """Atomically move queued -> processing; only one claimer wins."""

        session = self.session_factory()
        try:
            result = session.execute(
                update(DocumentRecord)
                .where(DocumentRecord.id == document_id, DocumentRecord.status == "queued")
                .values(status="processing", updated_at=_now())
            )
            session.commit()
            return bool(result.rowcount)
        except Exception:  # noqa: BLE001
            session.rollback()
            return False
        finally:
            session.close()


_worker: JobWorker | None = None


def start_job_worker(session_factory: Callable[[], Session], process: Callable[[int], None]) -> None:
    global _worker
    if os.getenv("JOB_WORKER_ENABLED", "true").lower() in {"0", "false", "no"}:
        return
    if _worker is None:
        _worker = JobWorker(session_factory, process)
        _worker.start()


def stop_job_worker() -> None:
    global _worker
    if _worker is not None:
        _worker.stop()
        _worker = None
