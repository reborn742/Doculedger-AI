from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base, DocumentRecord
from app.services.job_queue import JobWorker, ProcessingJob


@pytest.fixture()
def factory(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path/'q.db'}")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


def add_doc(factory, status, age=120):
    s = factory()
    d = DocumentRecord(
        filename="a.pdf", file_sha256="x" * 64, file_size=1, status=status,
        updated_at=datetime.now(timezone.utc) - timedelta(seconds=age),
    )
    s.add(d)
    s.commit()
    i = d.id
    s.close()
    return i


def status(factory, i):
    s = factory()
    v = s.get(DocumentRecord, i).status
    s.close()
    return v


def worker(factory, calls, **env):
    w = JobWorker(factory, lambda i: calls.append(i))
    w.grace, w.backoff, w.max_retries = 30, 0, 2
    return w


def test_recovers_interrupted_processing(factory):
    i = add_doc(factory, "processing")
    calls = []
    w = worker(factory, calls)
    assert w.recover_interrupted() == 1
    assert status(factory, i) == "queued"
    assert w.run_once() == 1 and calls == [i]


def test_fresh_queued_is_left_for_background_task(factory):
    i = add_doc(factory, "queued", age=1)
    calls = []
    assert worker(factory, calls).run_once() == 0 and calls == []


def test_stale_queued_is_claimed_once(factory):
    i = add_doc(factory, "queued")
    w = worker(factory, [])
    assert w._claim(i) is True
    assert w._claim(i) is False


def test_failed_is_retried_then_given_up(factory):
    i = add_doc(factory, "failed")
    calls = []
    w = worker(factory, calls)
    for _ in range(5):
        w.run_once()
        s = factory()
        s.get(DocumentRecord, i).status = "failed"
        s.commit()
        s.close()
    assert len(calls) == 2
    s = factory()
    assert s.get(ProcessingJob, i).retries == 2
    s.close()
