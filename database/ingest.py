"""Command-line entry point for idempotent project-data ingestion."""

from __future__ import annotations

import json

from backend.app.core.config import Settings
from backend.app.core.database import create_database_runtime
from backend.app.db.ingestion import ingest_all

def main() -> int:
    settings = Settings.from_environment()
    runtime = create_database_runtime(settings.database_url)
    if runtime.session_factory is None:
        raise RuntimeError("Set DATABASE_URL before running database ingestion.")
    try:
        with runtime.session_factory() as session:
            with session.begin():
                report = ingest_all(session, settings.data_dir)
        print(json.dumps(report, indent=2, sort_keys=True))
    finally:
        if runtime.engine is not None:
            runtime.engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
