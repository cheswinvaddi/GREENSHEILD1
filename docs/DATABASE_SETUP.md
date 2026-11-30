# GREEN SHIELD Database Setup

## Requirements

- PostgreSQL with the PostGIS extension available to the database server.
- Python 3.12 and the project virtual environment.
- A database role allowed to create/alter project tables and enable PostGIS
  (or a database administrator must enable PostGIS before the migration).

Install the project's Python dependencies:

```bash
.venv/bin/python -m pip install -r requirements.txt
```

Create a database and enable PostGIS as a database administrator. Replace
placeholders interactively or through a secrets manager; do not put real
passwords in source files or commit them:

```sql
CREATE ROLE green_shield LOGIN PASSWORD '<set-a-strong-password>';
CREATE DATABASE green_shield OWNER green_shield;
\connect green_shield
CREATE EXTENSION postgis;
```

The initial migration also runs `CREATE EXTENSION IF NOT EXISTS postgis`; the
role therefore needs extension privileges unless an administrator runs that
statement first.

## Environment

Set `DATABASE_URL` in the backend process environment. The driver must use
Psycopg 3; plain `postgresql://` URLs are normalized to the `psycopg` driver.
Example placeholder:

```text
DATABASE_URL=postgresql+psycopg://green_shield:change-me@localhost:5432/green_shield
```

`.env.example` contains placeholders only. The application does not load a
`.env` file automatically; export the value through your shell, deployment
environment or secrets manager. No credentials are returned by API responses
or intentionally included in application logs.

Without `DATABASE_URL`, the existing file-backed endpoints continue to work;
database endpoints respond with HTTP 503 until configured.

## Alembic migrations

Alembic is already initialized in `alembic.ini` and
`database/migrations/`. From the project root:

```bash
# One-time Alembic initialization for a newly created project only:
alembic init database/migrations

# Inspect revisions and create a schema change:
alembic history
alembic revision --autogenerate -m "describe schema change"

# Apply or roll back:
alembic upgrade head
alembic downgrade -1
alembic downgrade base
```

Set `DATABASE_URL` before invoking Alembic. Review generated migrations before
applying them; autogenerate is a draft and does not infer all database
constraints or data transformations. `alembic downgrade base` drops all
project tables but intentionally does not remove the shared PostGIS extension.

## Ingest current project products

Run migrations before ingestion. The importer reads the existing ward GeoJSON,
Phase 5 classification raster, Phase 6 LST/hotspot rasters, Phase 7 ward CSV,
Phase 8 recommendation GeoJSON, Phase 9 scenario CSV, and file-backed
acquisition catalog:

```bash
.venv/bin/python -m database.ingest
```

The import is safe to rerun: natural/source keys update existing rows instead
of duplicating them. It prints counts and any skipped/repaired geometry
details. The heat and land-cover records are zonal summaries of original
rasters, calculated with the raster's own CRS, transform, NoData mask and
pixel-center inclusion. Missing observations remain null; this process does
not modify or overwrite any Phase 1–10 product.

## Database-backed API

Start the backend after exporting `DATABASE_URL`:

```bash
.venv/bin/python -m backend.app.main
```

The versioned database endpoints use the configured
`GREENSHIELD_API_PREFIX` (default `/api/v1`):

| Endpoint | Query support |
|---|---|
| `GET /db/wards` | Optional WGS84 `west`, `south`, `east`, `north` bbox and `susceptibility_category`; `limit`/`offset`. |
| `GET /db/wards/{ward_id}` | Retrieve a single ward and its WGS84 geometry. URL-encode identifiers containing `/`. |
| `GET /db/heat-statistics` | Optional `ward_id` and `acquisition_date`; `limit`/`offset`. |
| `GET /db/land-cover-statistics` | Optional `ward_id`; `limit`/`offset`. |
| `GET /db/susceptibility` | Optional `ward_id` and category (`Very Low`, `Low`, `Moderate`, `High`, `Very High`). |
| `GET /db/recommendations` | Optional WGS84 bbox, `ward_id`, and `intervention_type`; `limit`/`offset`. |
| `GET /db/scenarios` | Optional `intervention_type`; `limit`/`offset`. |

Spatial query boxes are WGS 84 (EPSG:4326), matching stored GeoJSON geometries.
Response pages include `items`, `total`, `limit` and `offset`. Existing
file-backed API endpoints are unchanged.

## Tests and isolated test database

Unit and existing API tests do not require a live database. Full PostGIS
integration tests require a **separate disposable database** whose name
contains `test` and a user with schema/extension privileges. Point
`GREENSHIELD_TEST_DATABASE_URL` at that database; tests apply the real Alembic
migration, ingest existing project products, and exercise spatial queries.
Integration tests also roll the migration back and reapply it, so this database
is modified and must contain no data that needs to be retained:

```bash
export GREENSHIELD_TEST_DATABASE_URL='postgresql+psycopg://test_user:<password>@localhost:5432/green_shield_test'
.venv/bin/python -m unittest discover -s tests -p 'test_database_integration.py' -v
```

Do not point this variable at a production or project data database.

Run all project, backend and database-unit tests with:

```bash
.venv/bin/python -m unittest discover -s tests -v
```
