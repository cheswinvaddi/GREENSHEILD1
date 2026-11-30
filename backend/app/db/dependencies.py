"""FastAPI dependencies for database-backed endpoints."""

from __future__ import annotations

import logging
from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.core.database import DatabaseRuntime
from backend.app.core.errors import DatabaseUnavailable

logger = logging.getLogger("greenshield.database")


def get_database_session(request: Request) -> Iterator[Session]:
    runtime: DatabaseRuntime = request.app.state.database_runtime
    if runtime.session_factory is None:
        raise DatabaseUnavailable("Database access is not configured.")
    session = runtime.session_factory()
    try:
        yield session
    except SQLAlchemyError as exc:
        session.rollback()
        logger.exception("Database session failed.")
        raise DatabaseUnavailable("The database service is temporarily unavailable.") from exc
    finally:
        session.close()
