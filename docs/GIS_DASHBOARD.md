# GREEN SHIELD GIS Dashboard

## Architecture

The Phase 13 GIS explorer extends the existing Next.js/React-Leaflet
implementation. The heat-map route uses the client-only `AdvancedGisMap`;
other Phase 12 thematic pages keep the reusable single-product `GeoMap`.
Both map components use the same raster renderer, typed API client, CRS
conversion, and source feature data. No scientific analysis is reproduced in
the browser.

The advanced map holds one Leaflet map instance while layers are enabled,
disabled, or restyled. This preserves the current map position. Layer
visibility and opacity are separate controls; raster loading and errors are
tracked independently. GHMC ward polygons and cooling recommendation features
are GeoJSON layers. Hotspots are delivered as raster masks, not as vector
features; clicking a valid raster pixel reports its stored class or value.

## Layer sources

| Layer | Existing API product | Rendering notes |
|---|---|---|
| Land surface temperature | `GET /api/v1/heat-maps/{date}?layer=lst` | Existing Landsat LST in Celsius. Window-relative display stretch; not air temperature. |
| Heat intensity | `GET /api/v1/heat-maps/{date}?layer=intensity` | Existing five scene-relative intensity classes. |
| Heat hotspots | `GET /api/v1/hotspots/{date}` | Existing binary hotspot raster; positive pixels are drawn. |
| Land cover | `GET /api/v1/land-cover` | Existing exploratory five-class classification. |
| Susceptibility | `GET /api/v1/heat-susceptibility/class` | Existing weighted-overlay screening classes. |
| Cooling recommendations | `GET /api/v1/db/recommendations` or file-backed `GET /api/v1/cooling-recommendations` | Existing spatial screening features, not confirmed available sites. |
| GHMC wards | `GET /api/v1/db/wards` or file-backed `GET /api/v1/wards/boundaries` | Source ward boundaries; missing coverage remains missing. |

Acquisition dates come from `GET /api/v1/acquisitions`. Scene statistics come
from `GET /api/v1/hotspots/{date}/info`. File-backed ward susceptibility and
recommendation summaries come from `GET /api/v1/wards/statistics` and
`GET /api/v1/wards/recommendations`. Ward-specific heat measurements and
persisted susceptibility categories are shown only when the optional database
endpoints return records (`/api/v1/db/heat-statistics` and
`/api/v1/db/susceptibility`); otherwise they are labelled unavailable.

## Raster rendering and coordinate systems

The map sends only the visible WGS84 bounding box (`west`, `south`, `east`,
`north`) to the existing bounded-raster endpoints. The backend transforms the
requested bounds to the raster CRS, applies its configured pixel limit, and
returns a GeoTIFF window with georeferencing, NoData, and source tags. The
browser decodes that window with GeoTIFF.js, leaves invalid pixels
transparent, and converts its EPSG:32644 extent to WGS84 for Leaflet.

Source GHMC GeoJSON and GeoJSON exports use EPSG:4326. Projected raster data and
its cell-area calculations retain EPSG:32644. A GeoTIFF export preserves the
source file's CRS, affine transform, NoData value, and tags.

LST display colors use the valid values in each individual visible window.
The map can overlay two selected scene windows and shows their existing scene
statistics side-by-side, but each date has its own display stretch; users
should compare numeric scene statistics rather than color alone. The dataset
contains four Landsat observations over a limited period, not a long-term
climate time series.

## Ward interaction

The ward search matches both normalized database properties (`ward_name`,
`ward_id`) and the file-backed OSM boundary properties (`name`, `@id`).
Selecting a result or clicking a ward highlights it and zooms to its boundary.
The toolbar can repeat the zoom, reset to the source GHMC extent, or enter
browser full-screen mode. The map also displays the cursor's EPSG:4326
coordinates, a metric scale bar, a clear-selection action, and a popup
containing properties returned by the selected GeoJSON feature.

The selected-ward panel combines existing file-backed susceptibility and
recommendation summaries with optional database category and per-date heat
statistics. It does not derive a categorical ward score from a raster or
fill absent database fields. The comparison table uses the existing ward
summaries and retains each ward's available coverage rather than extrapolating
to unassessed areas.

## Time-based exploration

The selected Landsat scene drives LST, heat-intensity, and hotspot layers.
Users can choose another available acquisition and can optionally overlay a
second LST scene with a separate opacity control. The side-by-side scene panel
uses the precomputed mean LST, hotspot threshold/area, and valid-pixel
statistics for each selected date. Differences are observation-to-observation
comparisons only; four scenes cannot establish a trend.

## Exports

- **Recommendation GeoJSON:** exports source recommendation features whose
  feature bounding boxes overlap the current map extent. The output contains
  dataset name, description, EPSG:4326 CRS metadata, and the original feature
  properties. Bounding-box filtering may include a feature whose detailed
  geometry does not itself cross the viewport.
- **Ward GeoJSON:** downloads the existing GHMC ward boundaries with source
  feature properties, description, and EPSG:4326 CRS metadata.
- **Raster GeoTIFF:** downloads a bounded window for the selected product and
  acquisition. When a ward is selected, the request uses its geographic
  bounding rectangle; otherwise it uses the visible extent. The API supports
  rectangular windows, so the resulting file is not clipped to a selected
  ward polygon and may contain pixels outside GHMC where the source raster
  does.
- **Ward CSV:** exports the selected ward's available susceptibility,
  recommendation, and database heat-statistic fields. The first comment lines
  identify the dataset, explain its contents, and state that ward geometry is
  EPSG:4326 while raster-derived values use EPSG:32644. Missing values are
  blank.

Exports use the existing API products; no new analysis or synthetic attributes
are generated.

## Performance and loading behavior

- Raster windows are requested only for the current Leaflet extent.
- Each map request gets an `AbortController`; changing extent, date, or layer
  cancels the stale fetch and prevents its result from replacing current state.
- Completed raster windows use a small in-memory LRU cache (up to six entries,
  20 MiB total, and 8 MiB per entry). Cached buffers are copied before
  returning to a consumer.
- Raster requests are isolated per visible product, so one missing or failed
  layer does not hide other layers.
- Map-heavy modules remain client-only and are dynamically loaded; base
  dashboard routes do not eagerly initialize Leaflet.
- GeoJSON exports and map requests preserve source coordinate metadata; no
  full-resolution raster is downloaded for display.

## Known limitations and scientific safeguards

- LST describes satellite-observed land surface temperature, not atmospheric
  air temperature.
- The four acquisition dates cover a limited period and do not support
  long-term trend claims.
- Hotspots are scene-relative and available as raster pixels only.
- Susceptibility is an exploratory spatial screening indicator, not a
  validated human heat-risk prediction.
- Land-cover classification uncertainty, including weak bare-land and
  agricultural precision, remains relevant to downstream products.
- Recommendation geometries identify screened locations, not confirmed
  available parcels.
- Scenario outputs do not estimate temperature reductions.
- Correlation is not causation, and missing spatial coverage is never
  extrapolated.
- PostGIS is optional in local development. Ward boundaries and
  recommendations can use their file-backed API fallback; database-only
  ward heat statistics and susceptibility category fields remain unavailable
  if the database is not configured or not populated.
