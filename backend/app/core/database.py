"""Database engine and session configuration."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker


@dataclass(frozen=True)
class DatabaseRuntime:
    engine: Engine | None
    session_factory: sessionmaker[Session] | None


def normalize_database_url(database_url: str) -> str:
    url = make_url(database_url)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")
    if url.drivername != "postgresql+psycopg":
        raise ValueError("DATABASE_URL must use PostgreSQL with the Psycopg 3 driver.")
    return url.render_as_string(hide_password=False)


def create_database_runtime(database_url: str | None) -> DatabaseRuntime:
    if not database_url:
        return DatabaseRuntime(engine=None, session_factory=None)
    engine = create_engine(
        normalize_database_url(database_url),
        pool_pre_ping=True,
        future=True,
    )
    return DatabaseRuntime(
        engine=engine,
        session_factory=sessionmaker(bind=engine, autoflush=False, expire_on_commit=False),
    )


def get_session_factory(database_url: str) -> sessionmaker[Session]:
    """Return a session factory for standalone tools such as the data importer."""
    runtime = create_database_runtime(database_url)
    if runtime.session_factory is None:
        raise ValueError("A PostgreSQL DATABASE_URL is required.")
    return runtime.session_factory


def close_runtime(runtime: DatabaseRuntime) -> None:
    if runtime.engine is not None:
        runtime.engine.dispose()
