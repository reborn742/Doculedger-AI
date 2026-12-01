
import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "sqlite:///./doculedger.db",
)


def build_engine(database_url: str = DATABASE_URL) -> Engine:
    """Create a SQLAlchemy engine."""

    connect_args = {}

    if database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    return create_engine(
        database_url,
        connect_args=connect_args,
        pool_pre_ping=True,
    )


engine = build_engine()

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)


def initialize_database(target_engine: Engine = engine) -> None:
    """Create database tables if they do not already exist."""

    Base.metadata.create_all(bind=target_engine)
