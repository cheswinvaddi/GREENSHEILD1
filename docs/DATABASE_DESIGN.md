# GREEN SHIELD Database Design

## Purpose and data semantics

PostgreSQL/PostGIS stores reusable spatial and ward-level views of already
validated Phase 5–9 products. It is an application persistence and query layer;
it does not replace or rerun the scientific analysis modules. Imports are
idempotent upserts, and missing source observations remain `NULL` or absent
rather than being filled with inferred values.

The current ward GeoJSON is an RFC 7946 file with WGS 84 longitude/latitude
coordinates and no legacy `crs` member. Ward and recommendation geometries are
stored as `MULTIPOLYGON, SRID=4326`, appropriate for GeoJSON and API bounding
boxes. Area calculations for ward boundaries and raster-derived statistics use
the existing projected analysis CRS, EPSG:32644. Raster area is computed from
each source raster's affine transform, not from an assumed pixel size.

The GHMC ward file contains 145 features, and does not cover every GHMC pixel.
Unassigned recommendation features are retained with a null database `ward_id`
and their original `source_ward_id` (for example `GHMC_UNASSIGNED`).

## Entity relationships

```text
wards (ward_id unique)
  ├── heat_statistics (ward_id, acquisition_id unique)
  │     └── satellite_acquisitions (id)
  ├── land_cover_statistics (one current row per ward)
  ├── heat_susceptibility (one current row per ward)
  └── cooling_recommendations (zero or more spatial features)

intervention_scenarios (one row per scenario_id)
```

`heat_statistics`, `land_cover_statistics`, and `heat_susceptibility` reference
`wards.ward_id`. `heat_statistics.acquisition_id` references
`satellite_acquisitions.id`. Recommendation ward references are nullable to
preserve source footprints that fall outside the available ward polygons.
Scenario records are keyed by their Phase 9 scenario ID.

## Tables

All tables have an integer primary key and a database-generated `created_at`
timestamp, except where the source identifier is the principal lookup key.

| Table | Stored source data and null semantics | Constraints and useful indexes |
|---|---|---|
| `wards` | `ward_id`, `ward_name`, `geometry`, `area_km2`. Polygon area is calculated after transforming WGS 84 geometry to EPSG:32644. | Unique ward ID; GiST geometry index; ward ID index. |
| `satellite_acquisitions` | Acquisition date, satellite, sensor and source scene/product identifier. Imported from actual LST and Sentinel index files found by the existing product service. | Unique source/date/satellite/sensor; acquisition-date index. |
| `heat_statistics` | Per-ward/per-Landsat-date `mean_lst`, `min_lst`, `max_lst`, and `hotspot_area_km2`. Zonal values are read from existing Phase 6/3 rasters; missing pixels are excluded. LST fields are null when no valid observation exists; hotspot area is null if its raster is absent or its valid mask does not cover all valid LST pixels. | Unique ward/acquisition pair; ward and acquisition indexes; foreign keys to both parent tables. |
| `land_cover_statistics` | Five mapped class areas from existing Phase 5 class codes: built-up (1), vegetation (2), water (3), bare land (4), and agricultural land (5). Areas are counted from valid classified pixel centers per ward. All fields are null when no valid classified pixels exist in that ward; a class area is zero only when valid classified pixels exist but none belong to that class. | One row per ward; ward index and foreign key. |
| `heat_susceptibility` | Existing Phase 7 ward mean score and a `susceptibility_category` derived as the largest reported class area in that ward. Score/category remain null where source statistics provide no assessed class area. | One row per ward; category and ward indexes; foreign key. |
| `cooling_recommendations` | One row per Phase 8 GeoJSON feature, with intervention, priority, original properties/indicators in JSONB, spatial footprint and `screened_area_km2`. It is a screening footprint, not confirmed available/treatable land. | Unique SHA-256 source-feature key; GiST geometry index; ward index; nullable ward foreign key. |
| `intervention_scenarios` | Existing Phase 9 scenario ID/type, requested percent, selected area and actual coverage. `temperature_change_estimated` is required and false for imported Phase 9 scenarios. | Unique scenario ID; intervention-type index. |

`created_at` is an ingestion-record creation time; updating a source row does
not rewrite the scientific acquisition date or create a duplicate record.

## Spatial and analytical limitations

- Raster statistics use pixel-center inclusion (`all_touched=False`) and the
  source raster's own resolution, affine transform, CRS and NoData mask.
- Raster/ward overlap is incomplete. An absent ward row in a source summary or
  a null raster statistic is not a zero.
- Phase 5 bare-land and agricultural classes have weak precision; their
  database areas inherit that uncertainty.
- The Phase 7 susceptibility output is an unvalidated weighted overlay, not a
  human heat-risk prediction. The database category is only a compact,
  largest-area summary of the existing per-class ward output.
- Phase 8 recommendation area is screened raster area. Site availability,
  ownership and treatable area are unknown.
- Phase 9 scenarios report hypothetical coverage/composition only. No
  temperature reductions are stored or exposed.
- The acquisition window is four Landsat observations in April–May 2025 plus a
  Sentinel-2 acquisition; it does not support a long-term climate trend.

## Idempotent import keys

The importer uses PostgreSQL `INSERT ... ON CONFLICT`:

- wards: `ward_id`
- acquisitions: date, satellite, sensor and source identifier
- heat statistics: ward and acquisition
- land-cover statistics and susceptibility: ward
- recommendations: SHA-256 of canonical source feature properties and geometry
- scenarios: `scenario_id`

The importer reports source rows, repaired/skipped geometries and unmatched
ward references. It never writes to the original raster, CSV, GeoJSON or JSON
products.
