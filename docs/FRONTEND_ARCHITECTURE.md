# GREEN SHIELD Frontend Architecture

## Overview

The frontend is a responsive Next.js App Router application under `frontend/`.
It presents existing FastAPI analysis products and does not reproduce the
project's GIS or machine-learning algorithms. Scientific values shown in cards,
charts, tables and maps come from backend JSON, GeoJSON, PNG or GeoTIFF
responses. Missing values are displayed as unavailable rather than estimated.

## Structure

```text
frontend/
  app/                         Route pages and global styling
    about/
    heat-map/
    land-cover/
    recommendations/
    simulation/
    susceptibility/
  components/
    charts/                    Recharts views
    maps/                      Leaflet raster, boundary, layer and legend views
    pages/                     Dashboard view
    ui/                        Shared panels, indicators and async states
  hooks/                       Async API state hook
  lib/                         Typed API client and formatters
  types/                       API response interfaces
  public/
```

The root layout mounts the shared navigation shell. A light palette, system font
stack, restrained shadows and responsive grids are used throughout. Leaflet is
client-rendered inside the route components. OpenStreetMap raster tiles are
attributed in the map.

## Routes

| Route | Product |
|---|---|
| `/` | API-backed dashboard summary, scene-level heat charts, class-area charts and acquisition catalog |
| `/heat-map` | Independent raster/GeoJSON layers, ward search and detail, scene comparison, map controls, pixel inspection, and exports |
| `/land-cover` | Existing five-class map, class areas, reference agreement and class precision |
| `/susceptibility` | Susceptibility class raster, summary distribution and ward statistics |
| `/recommendations` | Existing recommendation GeoJSON, intervention filtering, evidence and priority details |
| `/simulation` | Existing scenario comparisons, allocation percentages, area summaries and comparison maps |
| `/about` | Project objectives, datasets, methodology and scientific limitations |

## API integration

The base API URL is configured with `NEXT_PUBLIC_API_BASE_URL` (default
`http://127.0.0.1:8000`). The client appends `/api/v1` unless the configured
URL already ends with that prefix.

### File-backed project products

The dashboard uses:

- `GET /api/v1/dashboard/summary` for precomputed area, coverage, count and
  accuracy-summary values.
- `GET /api/v1/acquisitions` for available satellite dates and products.
- `GET /api/v1/hotspots/{date}/info` for the actual per-scene LST and hotspot
  statistics.
- `GET /api/v1/wards/statistics` for ward susceptibility statistics.
- `GET /api/v1/wards/recommendations` for existing ward screening summaries.
- `GET /api/v1/intervention-scenarios` for existing Phase 9 scenario products.
- `GET /api/v1/cooling-recommendations` for recommendation GeoJSON.
- `GET /api/v1/wards/boundaries` for GHMC ward polygons.

### Database-backed products

The frontend requests PostGIS-backed records where useful:

- `GET /api/v1/db/wards` for spatial ward geometry.
- `GET /api/v1/db/susceptibility` for persisted category/score fields.
- `GET /api/v1/db/recommendations` for spatial recommendation features.
- `GET /api/v1/db/scenarios` for persisted scenario summaries.

Database-backed ward boundaries and recommendation features are preferred when
the database returns data. When those list endpoints return HTTP 503 because
the database is not configured—or return an empty list—the frontend falls back
to the existing file-backed GeoJSON endpoints. Other API errors are surfaced;
they are not converted into successful empty results. Scenario records are
reported as unavailable when PostGIS is not configured, while the actual
scenario maps and metrics continue to come from the file-backed catalog.

`GET /api/v1/health` is used only to show API connectivity. A healthy API does
not imply that PostGIS is configured.

### Raster map windows

The map uses the existing raster routes:

- `GET /api/v1/heat-maps/{date}?layer=lst|intensity`
- `GET /api/v1/hotspots/{date}`
- `GET /api/v1/land-cover`
- `GET /api/v1/heat-susceptibility/class`

Leaflet map movement requests a WGS84 bounding box (`west`, `south`, `east`,
`north`). FastAPI reprojects that box to the source raster CRS and returns a
cropped GeoTIFF with its CRS and dimensions in response headers. GeoTIFF.js
decodes the bounded data in the browser; proj4 converts its EPSG:32644 extent
to WGS84 for the Leaflet image overlay. The frontend leaves NoData pixels
transparent. It does not fetch whole rasters to render these map layers.

The Phase 13 heat-map explorer keeps one Leaflet instance and manages all
thematic products independently. Each visible raster layer requests the
current extent, has its own loading/error status and opacity, and is cancelled
when the extent/date/layer changes. Completed windows are held in a bounded
in-memory LRU. A second-scene LST overlay uses the selected comparison date;
scene statistics remain the precomputed `/hotspots/{date}/info` response.
Ward-specific heat fields are database-backed only and are labelled
unavailable when PostGIS has no record. See
[`GIS_DASHBOARD.md`](./GIS_DASHBOARD.md) for CRS and export details.

LST colors are linearly stretched to the valid values in each visible window,
so the legend describes a local relative display stretch and is not suitable
for comparing absolute temperatures across scenes. Categorical layers use
their documented class codes and fixed colors.

The scenario page uses the existing pre-rendered comparison PNG returned by
`GET /api/v1/intervention-scenarios/{scenario_id}/map`. Scenario allocation
values come from the existing scenario catalog; no simulated temperature
reduction is calculated or displayed.

## State and error handling

`lib/api.ts` centralizes typed JSON and raster requests and throws `ApiError`
for HTTP, network and malformed-response failures. The `useRemote` hook handles
loading, resolved, and error states while ignoring late results after unmount.
Shared components render explicit loading, error and empty states. Numeric
formatters display missing or non-finite values as “Unavailable.”

No sample or mock statistics are shipped in production components. API fixtures
appear only in tests.

## Scientific communication

- LST is labelled as land surface temperature, never as atmospheric air
  temperature.
- Four Landsat dates are described as a limited observation period, not as a
  long-term trend.
- Hotspots are described as scene-relative.
- The Phase 5 classification is exploratory; the reference year and weak
  bare-land/agricultural precision are disclosed.
- Susceptibility is a spatial screening indicator, not a validated human
  health-risk prediction.
- Recommendation footprints are not presented as confirmed available land.
- Scenario outputs are hypothetical allocation and coverage comparisons; no
  temperature reduction is inferred.
- Indicator correlation is not described as causal.

## Tests and development

From `frontend/`:

```bash
npm ci
cp .env.example .env.local
npm run dev
npm test
npx tsc --noEmit
npm run lint
npm run build
```

Jest tests cover API URL construction, error propagation, database fallback,
raster window metadata, value formatting, dashboard loading/error states,
navigation, and map legend rendering. For end-to-end data checks, start FastAPI
with the project data directory and open the frontend with its
`NEXT_PUBLIC_API_BASE_URL` set to that server.

## Environment and dependencies

`frontend/.env.example` contains the public API origin only. Database
credentials remain server-side and are never placed in the Next.js public
environment. Runtime dependencies are pinned in `frontend/package.json` and
`frontend/package-lock.json`; Jest and the testing-library packages are
development dependencies.
