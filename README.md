# GREEN SHIELD

**AI-Powered Urban Heat Island Mapping and Cooling Intervention Simulation System**

GREEN SHIELD is a geospatial environmental-intelligence project for the
**Greater Hyderabad Municipal Corporation (GHMC), Telangana, India**. It
processes satellite observations into documented land-surface, land-cover and
heat-susceptibility products, then serves those existing products through a
FastAPI backend and an interactive Next.js GIS dashboard.

The platform is designed for spatial screening and exploration. It does not
make clinical, engineering, parcel-availability, or guaranteed cooling claims.

## Contents

1. [Problem statement](#1-problem-statement)
2. [Project objectives](#2-project-objectives)
3. [Key features](#3-key-features)
4. [Technology stack](#4-technology-stack)
5. [System architecture](#5-system-architecture)
6. [Data sources](#6-data-sources)
7. [GIS and remote-sensing methodology](#7-gis-and-remote-sensing-methodology)
8. [Machine-learning methodology](#8-machine-learning-methodology)
9. [Backend architecture and API](#9-backend-architecture-and-api)
10. [PostgreSQL and PostGIS](#10-postgresql-and-postgis)
11. [Frontend pages](#11-frontend-pages)
12. [Project structure](#12-project-structure)
13. [Installation and setup](#13-installation-and-setup)
14. [Environment configuration](#14-environment-configuration)
15. [Preparing and regenerating data products](#15-preparing-and-regenerating-data-products)
16. [Running the backend](#16-running-the-backend)
17. [Running the frontend](#17-running-the-frontend)
18. [Testing](#18-testing)
19. [Screenshots](#19-screenshots)
20. [Scientific limitations and disclaimers](#20-scientific-limitations-and-disclaimers)
21. [Future enhancements](#21-future-enhancements)
22. [Author and acknowledgements](#22-author-and-acknowledgements)

## 1. Problem statement

Urban Heat Island (UHI) effects occur when built surfaces and urban form alter
the way heat is absorbed, stored, and released relative to surrounding areas.
Understanding where satellite-observed surface patterns overlap with built
cover, vegetation, water indicators, and repeated scene-relative hotspots can
help planners prioritize further investigation.

GREEN SHIELD brings these spatial inputs together for Hyderabad. It is an
exploratory GIS decision-support project—not a substitute for in-situ
temperature measurements, public-health assessment, engineering review, or
local planning decisions.

## 2. Project objectives

- Process documented Landsat and Sentinel observations with explicit QA and
  NoData handling.
- Produce reproducible, georeferenced land-surface-temperature, spectral-index,
  land-cover, heat-hotspot, and susceptibility outputs for the available GHMC
  coverage.
- Use a transparent, rule-based screen to describe potential cooling
  interventions, without asserting that screened sites are available.
- Compare hypothetical intervention-coverage scenarios using existing
  land-cover and heat-analysis products.
- Expose the resulting files and optional PostGIS summaries through reusable
  APIs and an interactive GIS frontend.
- Keep assumptions, uncertainty, source coverage, and scientific limitations
  visible to users.

## 3. Key features

- Landsat 8/9 Collection 2 Level-2 LST and reflectance preprocessing with
  source-metadata scaling, QA masks, and GHMC clipping.
- Sentinel-2 Level-2A reflectance and NDVI, NDBI, and NDWI products.
- Five-class Random Forest land-cover classification with spatial holdout
  evaluation against ESA WorldCover reference labels.
- Scene-relative heat-intensity and hotspot analysis, hotspot persistence
  across the four available Landsat observations, and ward summaries.
- A documented weighted-overlay susceptibility screen.
- Rule-based cooling recommendation footprints and ward-level strategies.
- Percentage-based intervention allocation scenarios with before/after
  land-cover comparisons; no temperature-reduction model.
- FastAPI endpoints for JSON, GeoJSON, and bounded GeoTIFF windows.
- Optional PostgreSQL/PostGIS persistence, migrations, spatial queries, and
  idempotent ingestion.
- Responsive dashboard with map layers, ward search and inspection, date
  comparison, charts, and data exports.

## 4. Technology stack

| Area | Implemented technologies |
|---|---|
| Frontend | Next.js App Router, React, TypeScript, Tailwind CSS, Leaflet, React-Leaflet, GeoTIFF.js, proj4, Recharts, Lucide React |
| Raster/GIS processing | Python 3.12, NumPy, Rasterio/GDAL runtime, GeoPandas, Shapely, PyProj, Matplotlib |
| API | FastAPI, Pydantic, Uvicorn, HTTPX |
| Machine learning | scikit-learn Random Forest |
| Database | PostgreSQL, PostGIS, SQLAlchemy 2, GeoAlchemy2, Alembic, Psycopg 3 |
| Testing | Python `unittest`, FastAPI test client, Jest, Testing Library, Playwright, TypeScript, ESLint |

OpenCV and XGBoost were included in early technology planning but are **not
required by the current implemented workflows**. The Phase 5 land-cover model
is a scikit-learn Random Forest.

## 5. System architecture

```mermaid
flowchart LR
  A[Landsat, Sentinel, WorldCover, GHMC boundaries] --> B[Preprocessing and QA]
  B --> C[GIS analysis and land-cover model]
  C --> D[Processed GeoTIFF, GeoJSON, CSV, JSON products]
  D --> E[FastAPI services]
  D --> F[Optional idempotent database ingestion]
  F --> G[PostgreSQL and PostGIS]
  E --> H[Next.js dashboard]
  G --> E
  H --> I[Maps, charts, ward inspection, exports]
```

Scientific workflows create the analysis products. The API reads and serves
those products; the frontend visualizes API responses and does not duplicate
the scientific algorithms. PostGIS is optional for file-backed functionality.

## 6. Data sources

| Source | Use in this project |
|---|---|
| Landsat 8/9 Collection 2 Level-2 | Four 2025 observations (April 14, April 22, April 30, and May 8) for surface temperature, surface reflectance, and scene-relative heat analysis. |
| Sentinel-2B Level-2A | May 7, 2025 observation (tile T44QKE); selected spectral bands and Scene Classification Layer support indices and land-cover features. |
| ESA WorldCover 10 m 2021 v200 | Tile N15E078 supplies reference class labels for the Phase 5 land-cover model; it is four years earlier than the 2025 Sentinel observation. Licensed CC BY 4.0; retain provider attribution when redistributing. |
| GHMC boundaries | GHMC study-area, ward, and zone GeoJSON inputs; ward coverage is incomplete relative to the GHMC area. |
| OpenStreetMap | Attributed basemap tiles in the web map. A locally available historical MBTiles extract is not used to confirm site availability. |

Raw satellite archives, extracted source bands, and derived rasters are large
local data assets and are not intended to be uploaded with the source code.
Obtain data from the respective providers and follow their terms of use.
Project input inventory and validation details are in
[`docs/DATA_INVENTORY.md`](docs/DATA_INVENTORY.md),
[`docs/PREPROCESSING.md`](docs/PREPROCESSING.md), and
[`docs/SCIENTIFIC_VALIDATION.md`](docs/SCIENTIFIC_VALIDATION.md).

## 7. GIS and remote-sensing methodology

### Preprocessing and quality control

- Landsat scale factors and offsets are read from each scene's MTL metadata.
  QA_PIXEL cloud, shadow, fill, and related flags, QA_RADSAT saturation, and
  source NoData are handled before analysis.
- Landsat surface temperature uses the scene's ST_B10 scale and offset,
  converts Kelvin to Celsius, and retains the native 30 m grid.
  `LST_C = ST_B10 × TEMPERATURE_MULT_BAND_ST_B10 + TEMPERATURE_ADD_BAND_ST_B10 − 273.15`.
- Sentinel reflectance scaling and offsets are read from SAFE product
  metadata. Cloud/shadow and other excluded SCL classes are documented.
- Sentinel outputs are clipped to GHMC. The 10 m reflectance inputs are
  averaged onto the 20 m B11/SCL analysis grid; invalid or unstable index
  ratios are masked rather than clipped into range.
- Source rasters are not modified. Missing or invalid pixels remain NoData and
  are not filled or spatially extrapolated.

### Spectral indices

The Sentinel-2 index products use:

- **NDVI:** `(B08 - B04) / (B08 + B04)`
- **NDBI:** `(B11 - B08) / (B11 + B08)`
- **NDWI:** `(B03 - B08) / (B03 + B08)` (green–NIR form)

The indices are dimensionless and use the May 7, 2025 Sentinel acquisition.
Their date and grid differ from the Landsat scenes.

### Land-cover classification

The project maps five classes: built-up, vegetation, water, bare land, and
agricultural land. Predictor features are Sentinel-2 reflectance bands
B02/B03/B04/B08/B11 and NDVI/NDBI/NDWI. ESA WorldCover 2021 classes are mapped
to the project categories and used as reference labels.

| Project class | ESA WorldCover 2021 labels |
|---|---|
| Built-up | 50 |
| Vegetation | 10, 20, 30, 90, 95, 100 |
| Water | 80 |
| Bare land | 60 |
| Agricultural land | 40 |

### Urban heat analysis

Each Landsat LST observation is analyzed independently. Heat intensity is
categorized using within-scene standardized anomalies; a hotspot is a valid
pixel with scene-relative z-score at least 1. Hotspot persistence requires a
pixel to be valid on all four dates and a hotspot on at least three. These are
short-period scene comparisons, not a long-term heat trend or a
ground-truth-measured urban-to-rural temperature contrast.

The analysis also calculates date-matched LST/spectral-index correlations and
summarizes LST by predicted land-cover class. These are descriptive
associations and comparisons; correlation does not establish causation.

### Heat susceptibility

Phase 7 computes an exploratory weighted overlay from normalized indicators:

`0.35 × LST rank + 0.20 × low-NDVI + 0.15 × NDBI + 0.10 × low-NDWI + 0.10 × land-cover score + 0.10 × (hotspot count / 4)`

The score is binned into five index categories (Very Low through Very High).
Weights, percentiles, and land-cover scores are design assumptions, not
parameters calibrated against independent susceptibility observations.

### Cooling recommendations

The rule-based screen combines high/very-high susceptibility, repeated
scene-relative hotspots, built-up classification, vegetation/moisture
indicators, and proximity rules where relevant. It reports evidence,
intervention, priority, and screened footprints for tree planting, urban
parks, green roofs, cool roofs, green corridors, waterbody conservation, and
permeable surfaces.

Roof and park recommendations are ward-level strategies because parcel,
building-footprint, ownership, and condition data are not available. Bare-land
and agricultural classes do not trigger recommendations because their Phase 5
precision is weak. Screened areas are not confirmed available or treatable
sites.

### Intervention scenarios

Phase 9 allocates requested percentages (default 5%, 10%, and 20%) over
intervention-specific eligible raster cells for vegetation increase,
built-up-to-green-space conversion, green roofs, tree coverage, and green
corridors. It compares hypothetical coverage and land-cover composition.
Selected cells and any class changes are scenario bookkeeping—not
observations, implementation plans, or predicted temperature changes.

See the phase reports under [`docs/`](docs/) for thresholds, assumptions,
outputs, and validation details.

## 8. Machine-learning methodology

The implemented classifier is a scikit-learn Random Forest trained using
Sentinel-2 reflectance and spectral-index features with ESA WorldCover 2021
labels. The implementation uses class-balanced training samples and spatially
separated projected blocks for its holdout comparison, reducing the risk of
nearby pixels appearing in both training and validation partitions.

The configured model uses 300 trees, square-root feature sampling, a minimum
leaf size of two, balanced subsampling, and a fixed random seed. Five thousand
reference-labelled pixels per class are sampled from training blocks; spatial
holdout blocks are kept separate.

The holdout measures agreement with a spatial portion of the same older
WorldCover reference product—not independent contemporary field accuracy.
Bare-land and agricultural precision is especially weak, so those map classes
are exploratory and are excluded from cooling-intervention triggers. Model
settings, class mapping, split design, per-class results, and limitations are
documented in [`docs/LAND_COVER_CLASSIFICATION.md`](docs/LAND_COVER_CLASSIFICATION.md).

## 9. Backend architecture and API

The Python FastAPI service uses Pydantic response/request models and reads
existing analysis products through reusable services. It supports CORS,
logging, Swagger/OpenAPI, file-backed products, optional database-backed
records, and bounded raster-window responses. The configured API prefix
defaults to `/api/v1`.

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/health` | API status. A healthy API does not imply PostGIS is configured. |
| `GET /api/v1/acquisitions` | Available satellite dates and products. |
| `GET /api/v1/dashboard/summary` | Existing dashboard summary values. |
| `GET /api/v1/heat-maps/{date}?layer=lst\|intensity` | Bounded LST or heat-intensity GeoTIFF. |
| `GET /api/v1/hotspots/{date}` | Bounded hotspot GeoTIFF. |
| `GET /api/v1/hotspots/{date}/info` | Precomputed scene statistics. |
| `GET /api/v1/land-cover` | Bounded land-cover GeoTIFF. |
| `GET /api/v1/heat-susceptibility/{score\|class}` | Bounded susceptibility GeoTIFF. |
| `GET /api/v1/wards/boundaries` | GHMC ward GeoJSON. |
| `GET /api/v1/wards/statistics` | Existing ward-level susceptibility statistics. |
| `GET /api/v1/wards/recommendations` | Existing ward-level recommendation summaries. |
| `GET /api/v1/cooling-recommendations` | Recommendation GeoJSON with optional filters. |
| `GET /api/v1/intervention-scenarios` | Existing scenario catalog. |
| `GET /api/v1/intervention-scenarios/{scenario_id}/raster` | Scenario GeoTIFF. |
| `GET /api/v1/intervention-scenarios/{scenario_id}/map` | Scenario comparison image. |

Raster endpoints accept bounded WGS84 extents or supported pixel windows and
return georeferenced GeoTIFF responses. GeoJSON endpoints return existing
spatial features; missing products and invalid/out-of-bounds requests remain
explicit API errors. Interactive API documentation is available at `/docs`
and `/redoc`.

## 10. PostgreSQL and PostGIS

PostGIS is an optional persistence and spatial-query layer; the existing
file-backed API continues to work without it. SQLAlchemy 2, GeoAlchemy2,
Alembic, and Psycopg 3 support database access, geometry models, migrations,
and ingestion.

The schema stores wards, satellite acquisitions, heat statistics, land-cover
statistics, susceptibility summaries, cooling recommendations, and
intervention-scenario summaries. Geographic geometries use EPSG:4326 for
GeoJSON and spatial API bounds; area calculations use the project's
EPSG:32644 analysis grid. Geometry validation, GiST indexes, and idempotent
source-key upserts are implemented. Missing data remains null or absent.

For database creation, migrations, ingestion, endpoints, and isolated
integration tests, see [`docs/DATABASE_SETUP.md`](docs/DATABASE_SETUP.md) and
[`docs/DATABASE_DESIGN.md`](docs/DATABASE_DESIGN.md).

Database-backed API endpoints include:

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/db/wards` and `/api/v1/db/wards/{ward_id}` | Ward geometry, optional bounding-box and susceptibility-category filtering, or one selected ward. |
| `GET /api/v1/db/heat-statistics` | Ward/acquisition heat statistics. |
| `GET /api/v1/db/land-cover-statistics` | Ward land-cover areas. |
| `GET /api/v1/db/susceptibility` | Persisted ward score/category. |
| `GET /api/v1/db/recommendations` | Spatial recommendation features, with optional spatial and attribute filters. |
| `GET /api/v1/db/scenarios` | Persisted intervention-scenario summaries. |

## 11. Frontend pages

| Route | Contents |
|---|---|
| `/` | API-backed project overview, summary cards, heat and land-cover charts, susceptibility distribution, acquisition information, and map preview. |
| `/heat-map` | Interactive multi-layer GIS map, ward search/details/comparison, date-based heat exploration, map controls, pixel inspection, and exports. |
| `/land-cover` | Existing five-class map and distributions with classification limitations. |
| `/susceptibility` | Existing susceptibility map, categories, and ward summaries; explicitly not a human-health-risk prediction. |
| `/recommendations` | Existing intervention suggestions, evidence, priorities, and screened recommendation map. |
| `/simulation` | Existing scenario allocations, comparison maps, and land-cover composition; no temperature-reduction estimates. |
| `/about` | Project objectives, sources, methodology, technology, and limitations. |

The heat-map explorer supports independent layers, per-layer opacity and
status, acquisition comparison, ward selection/search/zoom, full-screen and
extent controls, coordinate/scale readouts, GeoJSON/CSV exports, and bounded
GeoTIFF downloads. See
[`docs/GIS_DASHBOARD.md`](docs/GIS_DASHBOARD.md) and
[`docs/FRONTEND_ARCHITECTURE.md`](docs/FRONTEND_ARCHITECTURE.md).

## 12. Project structure

```text
.
├── backend/
│   └── app/                 FastAPI routes, config, schemas, DB, services, utilities
├── database/
│   ├── migrations/          Alembic revisions
│   └── ingest.py            Idempotent import of existing products
├── data/
│   ├── raw/                 Local source archives, boundaries, and reference data
│   └── processed/           Local derived rasters, maps, and summaries
├── docs/                    Data, methods, phase, database, and UI documentation
├── frontend/
│   ├── app/                 Next.js App Router pages
│   ├── components/          Shared UI, maps, and charts
│   ├── hooks/               API state hooks
│   ├── lib/                 API client, exports, and formatting helpers
│   ├── types/               API response types
│   ├── e2e/                 Playwright full-system browser workflows
│   └── playwright.config.ts Isolated local API/frontend test servers
├── scripts/
│   ├── download_data/       Data acquisition utilities
│   ├── preprocessing/       Satellite extraction, validation, and processing
│   ├── analysis/            Heat, susceptibility, recommendation, and scenario workflows
│   └── ml/                  Land-cover feature preparation, training, and evaluation
├── tests/                   Python analysis, ingestion, API, and data integration tests
├── .env.example             Placeholder environment configuration
├── .gitignore               Secrets, environments, and large local data exclusions
└── requirements.txt         Python dependencies
```

## 13. Installation and setup

### Requirements

- Python 3.12.
- Node.js and npm compatible with the pinned Next.js version.
- Source satellite/reference data and required processed products for the
  workflows or API routes being used.
- PostgreSQL with PostGIS only if database-backed endpoints are required.

### Python environment

From the project root:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
```

### Frontend dependencies

```bash
cd frontend
npm ci
cp .env.example .env.local
cd ..
```

Large satellite archives, raw reference rasters, extracted bands, and generated
rasters/models are local inputs or outputs and are intentionally excluded by
`.gitignore`. Obtain source data from providers and prepare it under the paths
expected by the processing scripts. Never delete or overwrite existing
scientific products just to follow setup commands.

## 14. Environment configuration

The repository root `.env.example` contains placeholders. The backend does
**not** automatically load `.env`; export values in the process environment or
use a deployment secrets manager. Do not commit `.env`, `.env.local`, actual
database URLs, passwords, API keys, or private configuration.

| Variable | Purpose | Example/default |
|---|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | Frontend FastAPI origin. Configure in `frontend/.env.local`. | `http://127.0.0.1:8000` |
| `API_HOST`, `API_PORT` | Backend bind host and port. | `0.0.0.0`, `8000` |
| `GREENSHIELD_API_PREFIX` | Versioned route prefix. | `/api/v1` |
| `GREENSHIELD_PROJECT_ROOT` | Optional project-root override used to resolve relative data paths. | Inferred from the backend package |
| `GREENSHIELD_DATA_DIR` | Root directory for source and processed products. | `./data` |
| `GREENSHIELD_CORS_ORIGINS` | Allowed browser origins. | Localhost origins on port 3000 |
| `API_MAX_RASTER_PIXELS` | Maximum raster pixels per bounded read. | `4000000` |
| `LOG_LEVEL` | Backend log level. | `INFO` |
| `DATABASE_URL` | PostgreSQL/PostGIS connection using Psycopg 3. | Placeholder in `.env.example`; replace locally |
| `GREENSHIELD_TEST_DATABASE_URL` | Separate disposable PostGIS test database. | Set only when running DB integration tests |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Example provisioning values in `.env.example`; FastAPI connects using `DATABASE_URL`. | Local setup only; replace the password |

Keep the public API URL free of credentials. Database credentials must remain
server-side.

## 15. Preparing and regenerating data products

These commands are for rebuilding products when the required source data is
available. They are not required to run frontend-only checks. Review the
phase-specific documentation and existing outputs first; most runners require
an explicit `--overwrite` before replacing products.

```bash
# Inspect archive members, then selectively extract required source bands.
.venv/bin/python scripts/preprocessing/extract_satellite_bands.py --dry-run
.venv/bin/python scripts/preprocessing/extract_satellite_bands.py
.venv/bin/python scripts/preprocessing/validate_rasters.py
.venv/bin/python scripts/preprocessing/run_preprocessing.py

# Phase 5: prepare features, train, predict, and evaluate.
.venv/bin/python scripts/ml/download_worldcover.py
.venv/bin/python scripts/ml/prepare_features.py
.venv/bin/python scripts/ml/train_model.py
.venv/bin/python scripts/ml/predict_landcover.py
.venv/bin/python scripts/ml/evaluate_model.py

# Phases 6–9: existing analysis workflows.
.venv/bin/python -m scripts.analysis.run_urban_heat
.venv/bin/python scripts/analysis/heat_susceptibility.py
.venv/bin/python scripts/analysis/cooling_recommendations.py
.venv/bin/python scripts/analysis/cooling_simulation.py
```

The workflows preserve original archives and use documented output locations
under `data/processed/`. For detailed options and phase-specific tests, see
[`docs/PREPROCESSING.md`](docs/PREPROCESSING.md),
[`docs/LAND_COVER_CLASSIFICATION.md`](docs/LAND_COVER_CLASSIFICATION.md),
[`docs/URBAN_HEAT_ANALYSIS.md`](docs/URBAN_HEAT_ANALYSIS.md),
[`docs/HEAT_SUSCEPTIBILITY.md`](docs/HEAT_SUSCEPTIBILITY.md),
[`docs/COOLING_RECOMMENDATIONS.md`](docs/COOLING_RECOMMENDATIONS.md), and
[`docs/COOLING_SIMULATION.md`](docs/COOLING_SIMULATION.md).

## 16. Running the backend

From the project root, configure the environment and start FastAPI:

```bash
export GREENSHIELD_DATA_DIR=./data
export GREENSHIELD_CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
# Optional: set DATABASE_URL only after configuring PostGIS.
.venv/bin/python -m backend.app.main
```

The API listens at `http://127.0.0.1:8000` by default. Browse the OpenAPI
Swagger UI at <http://127.0.0.1:8000/docs> or ReDoc at
<http://127.0.0.1:8000/redoc>. Configure a different host/port or data
directory using the environment variables above.

### Optional database setup

Create/configure a PostGIS database, set `DATABASE_URL`, apply migrations, and
ingest existing project products:

```bash
.venv/bin/alembic upgrade head
.venv/bin/python -m database.ingest
.venv/bin/python -m backend.app.main
```

Database-backed API paths are under `/api/v1/db/`; without PostGIS, they return
an unavailable response while file-backed products continue to work. Follow
[`docs/DATABASE_SETUP.md`](docs/DATABASE_SETUP.md) and use only a disposable,
separate database for integration tests.

## 17. Running the frontend

In another terminal:

```bash
cd frontend
cp .env.example .env.local   # If not already created
npm run dev
```

Open <http://localhost:3000>. Set `NEXT_PUBLIC_API_BASE_URL` in
`frontend/.env.local` if FastAPI is not running at its default local address.
The backend must allow the frontend's origin in `GREENSHIELD_CORS_ORIGINS`.

## 18. Testing

**Phase 14 status: validated.** The current local-data run passed 64 Python
tests (including isolated PostGIS), 35 Jest tests, and 6 Playwright workflows.
TypeScript, ESLint, and the production build also passed. Python and npm
dependency audits found no known vulnerabilities after the GeoPandas patch
update. The detailed test environment, coverage,
observations, and limitations
are recorded in [`docs/INTEGRATION_TEST_REPORT.md`](docs/INTEGRATION_TEST_REPORT.md).

From the project root, run the Python suite:

```bash
.venv/bin/python -m unittest discover -s tests -v
```

PostGIS integration tests require `GREENSHIELD_TEST_DATABASE_URL` to point to a
separate disposable test database. They apply and roll back migrations and
modify that database; never point the variable at production or retained
project data.

From `frontend/`, run:

```bash
npm test
npx tsc --noEmit
npm run lint
npm run build
npx playwright install chromium  # first run only
npm run test:e2e
```

The Playwright configuration starts local API and frontend servers on dedicated
ports and clears `DATABASE_URL` for the API process. E2E and scientific-output
tests require the ignored local processed products; PostGIS tests require an
isolated test database with PostGIS and `GREENSHIELD_TEST_DATABASE_URL`
configured. Those tests report an explicit skip reason when their local
prerequisites are absent.

## 19. Screenshots

Screenshots are not included yet. Add reviewed, non-sensitive captures here
when available:

| View | Future image |
|---|---|
| Main dashboard | `docs/screenshots/dashboard.png` |
| Advanced heat-map explorer | `docs/screenshots/heat-map.png` |
| Land-cover and susceptibility | `docs/screenshots/land-cover-susceptibility.png` |
| Recommendations and scenarios | `docs/screenshots/recommendations-simulation.png` |

## 20. Scientific limitations and disclaimers

- Landsat LST is satellite-retrieved **land-surface temperature**, not air
  temperature or direct human exposure.
- Four Landsat dates span a limited April–May 2025 period; they do not
  establish a long-term climate trend or climatology.
- Scene-relative hotspots and the weighted-overlay susceptibility index are
  exploratory. Susceptibility is not a validated human-health-risk prediction.
- Land-cover labels are predictions against older ESA WorldCover reference
  data. Bare-land and agricultural precision is weak; area estimates and
  downstream screening inherit this uncertainty.
- Ward boundaries have incomplete spatial coverage. Missing areas and
  statistics remain unavailable rather than extrapolated.
- Recommendation geometries are screened evidence, not confirmed available
  parcels, suitable roofs, or treatable areas.
- Scenario outputs describe hypothetical eligible-pixel allocation and
  land-cover composition only. No temperature reduction, health effect,
  implementation success, cost, or feasibility is estimated.
- Index correlation and spatial co-location do not establish causation.

For the detailed data and validation record, see
[`docs/SCIENTIFIC_VALIDATION.md`](docs/SCIENTIFIC_VALIDATION.md) and the phase
reports linked above.

## 21. Future enhancements

Potential future work, subject to suitable data and validation:

- Contemporary independent land-cover reference labels and field validation.
- Additional seasons and years of satellite observations with documented
  acquisition and cloud-quality handling.
- Ground-level air-temperature and weather observations for comparison with
  satellite LST.
- Current cadastral, building, roof, street-tree, ownership, and utility data
  to assess site feasibility—subject to access, privacy, and data-quality
  constraints.
- Sensitivity analysis and independent calibration of the susceptibility
  screening weights.
- A calibrated empirical or physical intervention-response model, only after
  appropriate local measurements and validation are available.
- Expanded database deployment and monitoring for complete, well-described
  spatial coverage.

These are proposals, not features currently implemented.

## 22. Author and acknowledgements

**Author:** [cheswinvaddi](https://github.com/cheswinvaddi)

**Project:** GREEN SHIELD, B.Tech final-year project

**Study area:** Hyderabad, Telangana, India

Acknowledgements go to the USGS Landsat program, the Copernicus Sentinel
program, ESA WorldCover, GHMC boundary-data providers, OpenStreetMap
contributors, and the open-source communities behind the software listed
above. Please preserve source citations, data licenses, and required
attribution when reusing or redistributing their data.
