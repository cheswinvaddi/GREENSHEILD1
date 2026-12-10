# Phase 14 — Full System Integration Test Report

**Status: Passed**  
**Project:** GREEN SHIELD — Urban Heat Island Analysis and Cooling Recommendation Platform  
**Study area:** GHMC, Hyderabad, Telangana, India  
**Validation date:** 2026-11-30

## 1. Executive summary

The existing satellite-to-dashboard system was tested without rerunning
scientific workflows or changing source/processed data. The final run passed
**105 test cases**: 64 Python tests, 35 Jest tests, and 6 Playwright workflows.
There were **0 failures and 0 skipped tests** in this local-data run.
TypeScript, ESLint, the production build, Python dependency audit, and npm
dependency audit also passed.

Testing used actual local products and a short-lived, isolated PostGIS test
database. The existing PostgreSQL 17 service and project data were not used as
test targets. One vulnerable dependency pin was updated from GeoPandas 1.1.1
to the fixed 1.1.2 patch release; the complete Python/PostGIS and browser
integration suites passed after the update.

## 2. System architecture tested

Satellite archives, ESA WorldCover, and GHMC boundaries feed the documented
preprocessing and analysis scripts. These create local GeoTIFF, GeoJSON, CSV,
and JSON products under `data/processed/`. FastAPI reads those products,
provides metadata and spatial summaries, and serves bounded raster windows.
Optional PostGIS ingestion persists selected summaries and geometries.
Next.js uses the typed API client to render the dashboard, seven routes, maps,
charts, ward details, date comparisons, and exports.

Scientific algorithms and datasets were treated as read-only throughout these
tests. No preprocessing, classification, heat analysis, recommendation, or
scenario-generation command was run.

## 3. Test environment

- macOS on Apple silicon; Python 3.12.14 virtual environment.
- Node.js 22.22.0 and npm 10.9.x; frontend Next.js 16.4.6.
- Browser tests used Playwright 1.65.1 with Chromium 159.
- File-backed API and UI tests used the existing local processed products.
- PostGIS tests used a disposable PostgreSQL 18.7 server on localhost and an
  isolated database named `greenshield_phase14_4ee16488_test`, with PostGIS
  3.7.0. The regular PostgreSQL 17 service was left untouched.
- Playwright started the API on `127.0.0.1:38100` and Next.js on
  `127.0.0.1:3301`; the API process had `DATABASE_URL` cleared to ensure the
  browser suite used file-backed APIs and exercised optional-database 503
  behavior.
- OpenStreetMap tile requests were blocked in browser tests; local API
  responses and raster overlays remained active.

## 4. Test plan and results

| Area | Verification | Actual result |
|---|---|---|
| Scientific products | Presence, CRS, dimensions, resolution, NoData, grid alignment, manifest lineage, and upstream references for Landsat, Sentinel, land cover, heat, susceptibility, recommendations, and scenarios. | Passed. Products were read-only; invalid coverage remained NoData. |
| GHMC boundaries | Geometry validity and independent projected ward-coverage calculation. | Passed: 145 wards cover 90.2192% of the GHMC polygon; approximately 59.6124 km² remains outside ward polygons. |
| File-backed API | Health, acquisition catalog, dashboard summary, ward data, hotspot information, recommendations, scenarios, CORS, invalid bounds, bounded rasters, pixel cap, and absent-PostGIS response. | Passed against actual local products. Optional DB API returned expected HTTP 503; file-backed endpoints remained available. |
| Isolated PostGIS | Connection, migrations and schema checks, geometry SRIDs/validity, spatial indexes, ingestion/idempotence, spatial API queries, transaction rollback, migration rollback/reapplication. | Passed: all 5 PostGIS integration tests used the isolated database. |
| Frontend unit tests | Jest/Testing Library. | Passed: 12 suites, 35 tests. |
| Browser end-to-end | Dashboard, GIS layers/opacity, date comparison, ward search/selection, controls, exports, recommendations, scenarios, all routes, and mobile navigation. | Passed: all 6 workflows. |
| Static/build/security checks | TypeScript, ESLint, production build, npm audit, pip-audit, and pip check. | Passed; no known dependency vulnerabilities or broken Python requirements remained. |

### Scientific-product checks

- Four Landsat LST and four surface-reflectance products were present on
  EPSG:32644, 30 m grids of 1350 × 995.
- The four Landsat observations are 2025-04-14, 2025-04-22, 2025-04-30,
  and 2025-05-08, spanning 24 days.
- Sentinel-2B indices and land-cover products use the documented EPSG:32644,
  20 m grid of 2024 × 1492. Feature metadata records the May 7, 2025
  acquisition and the NDVI, NDBI, and NDWI feature lineage.
- Per-scene heat intensity, hotspot, and LST-anomaly outputs align with the
  Landsat grid. Hotspot persistence, susceptibility, cooling-priority, and
  all 15 scenario rasters were present and georeferenced.
- Read-only mask checks found both valid and NoData samples in representative
  products; boundary gaps were not filled. Recommendation geometries were
  valid GeoJSON features.
- Classification metadata records ESA WorldCover 2021 labels as a reference
  for May 2025 Sentinel features (four-year offset). Recorded reference
  precision is 0.0659 for bare land and 0.2134 for agricultural land; these
  are agreement metrics against that older reference, not independent
  contemporary ground truth.

### API and database checks

The Python suite executed 64 tests, including actual-data API checks and the
existing analysis/backend tests. Five PostGIS tests passed on the isolated
database. They validated the expected project tables plus Alembic metadata,
EPSG:4326 ward geometries, GiST indexes, ingestion counts, repeat-ingestion
idempotence, database spatial filtering, and a forced transaction rollback.
Ingestion contained 145 wards, 5 acquisitions, 580 heat-statistic records,
145 land-cover records, 145 susceptibility records, 696 recommendations, and
15 scenarios.
Alembic upgrade, downgrade, and reapplication completed; `alembic check`
reported no pending migration operations.

The API returned 200 for file-backed health, acquisition, summary, ward,
hotspot, recommendation, scenario, and bounded-raster checks. Geographic
bounds returned a 73 × 75 raster window with EPSG:32644 metadata. Reversed
bounds returned 422. With the test limit set to 100,000 pixels, a full
1350 × 995 LST request returned 413. With no database configured, the
database route returned the expected 503 while file-backed products remained
usable.

### Frontend and browser workflows

- Jest: **12 suites / 35 tests passed**.
- Playwright: **6 workflows passed**:
  1. Dashboard metrics, map preview, and four-date selector.
  2. GIS date/layer/opacity controls, comparison overlay, ward search and
     selection, zoom/reset/full-screen, coordinates, scale, and clear action.
  3. Ward/recommendation GeoJSON, selected-ward CSV, and bounded GeoTIFF
     downloads; file types and basic contents/CRS metadata were checked.
  4. Recommendation map, evidence records, and screening caveat.
  5. Existing scenario selection, precomputed map, bounded scenario raster,
     and no-temperature-reduction disclosure.
  6. All seven routes and mobile navigation.
- Screenshots were captured under ignored `frontend/test-results/`.
- TypeScript and ESLint passed. `next build` compiled and prerendered `/`,
  `/heat-map`, `/land-cover`, `/susceptibility`, `/recommendations`,
  `/simulation`, and `/about`.

## 5. Performance observations

The browser suite recorded **32,052,392 bytes (~30.6 MiB) of Chromium
JavaScript heap** after GIS interactions. This is one local observation, not a
limit or benchmark, and does not include GPU/raster image memory.

The API request logger and test-client runs confirmed bounded raster requests
and successful server readiness. Representative local request timings varied
with filesystem cache and concurrent validation, so they are not treated as
latency guarantees. Existing Jest coverage passed for bounded-window caching,
stale raster request cancellation, and abort handling. A controlled load,
throughput, or peak-memory benchmark was not performed.

## 6. Security and environment findings

- The first Python dependency audit identified `geopandas==1.1.1` as affected
  by PYSEC-2026-62 / CVE-2025-69662, a SQL-injection issue in `to_postgis()`.
  A repository search found no use of `GeoDataFrame.to_postgis()`. The pin is
  now `geopandas==1.1.2`, the upstream fixed patch release; the complete
  Python/PostGIS suite was rerun successfully.
- Final `pip-audit -r requirements.txt`: no known vulnerabilities.
- Final `npm audit`: zero vulnerabilities.
- `pip check`: no broken requirements.
- No `.env` or private environment files were found in the repository scan.
  Root and frontend ignore rules cover secrets, virtual environments,
  dependencies, build output, satellite/raster data, local databases, logs,
  and Playwright artifacts.
- CORS preflight for the configured local frontend origin passed. Raster
  dimensions and error responses were validated; test servers were bound to
  localhost and the E2E API had no database URL.

## 7. Scientific integrity checks

The implementation and product metadata preserve these limitations:

1. Landsat LST is land-surface temperature, not air temperature.
2. There are four Landsat observations over 24 days; they do not establish a
   long-term climate trend.
3. Land-cover evaluation is against older ESA WorldCover reference labels;
   bare-land and agricultural precision remain weak.
4. Ward polygons cover 90.2192% of GHMC, not the whole municipal area.
5. Susceptibility is an exploratory spatial screening indicator, not a
   validated human heat-risk prediction; ground-truth validation is false.
6. Cooling recommendation locations are screening suggestions, not confirmed
   available parcels.
7. Scenario outputs allocate land-cover classes and do not estimate actual
   temperature reductions.
8. Correlation does not prove causation.
9. Missing or invalid source coverage remains NoData/unavailable rather than
   being extrapolated.

The four-scene window, classification metrics, ward coverage, and scenario
temperature flags were checked against existing metadata and products. No
scientific result was generated or altered for this phase.

## 8. Bugs discovered and fixes

- No application, API-contract, scientific-product, or database integration
  defect was verified.
- Jest initially discovered the new Playwright `.spec.ts` file as a unit test.
  Jest now explicitly excludes `frontend/e2e/`; Jest and Playwright both pass
  independently.
- The GeoPandas advisory was fixed with the 1.1.2 dependency pin described
  above.

## 9. Warnings and remaining limitations

- The test environment emits a Starlette/httpx deprecation warning and
  Rasterio affine-operation pending-deprecation warnings. A NoData-mask check
  also emits Rasterio's `NodataShadowWarning` for a raster whose NoData
  metadata shadows its alpha band. These warnings did not fail tests; the
  raster masks were read using the declared NoData behavior.
- Ward coverage and source raster coverage remain incomplete as documented.
- Browser heap and request timings are observations only; no formal load,
  concurrency, or peak-memory benchmark was run.
- Tests that require ignored local scientific products or PostGIS explicitly
  skip with a reason when those prerequisites are absent in another checkout.
  No tests were skipped in this validation run.

## 10. Final Phase 14 status

**Passed and validated.** Final counts: **64 Python + 35 Jest + 6 Playwright
= 105 tests passed; 0 failed; 0 skipped.** Backend, frontend, isolated
database, E2E, and scientific-integrity checks passed. Phase 14 introduced
tests/documentation, Playwright test infrastructure, and the GeoPandas
security patch only. Phases 1–13 and their scientific algorithms and outputs
remain intact. Phase 15 deployment work has not started.
