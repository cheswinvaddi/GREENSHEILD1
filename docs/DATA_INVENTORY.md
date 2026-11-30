# GREEN SHIELD data inventory

**Study area:** Hyderabad, Telangana, India  
**Inventory date:** 2026-11-30  
**Scope:** This is the Phase 2 archive-intake snapshot: archive member names and
metadata, required-band presence, boundary metadata, Sentinel tile coverage, and
the available infrastructure extract. At inventory time nothing was extracted
or modified and no image processing was performed. Phase 3 follow-up results
are recorded at the end of this document and in the linked validation and
processing reports.

## Summary

- Four Landsat 8/9 Collection 2 Level-2 L2SP TAR archives were found. Each has
  27 non-empty members, and all ten requested Landsat products are present in
  every archive.
- One Sentinel-2B Level-2A SAFE ZIP was found. It contains 95 members; its CRC
  test passed, and all six requested bands are present at their expected
  resolutions.
- The Sentinel tile T44QKE spatially covers the GHMC area in
  `ghmc-area.geojson`, based on the tile geocoding in its metadata and the
  projected extent of the GHMC boundary coordinates.
- All three boundary GeoJSON files parse successfully and contain closed,
  numeric longitude/latitude rings. Full topological validity was not tested.
- No standalone `.pbf` or `.osm.pbf` file was found. An OpenMapTiles `.mbtiles`
  vector-tile database is present instead; this is not a raw OSM PBF extract.

## Landsat archives

All archives are Collection 2, Tier 1, processing level L2SP. Acquisition dates,
spacecraft, archive sizes, and MTL cloud-cover values are:

| Archive | Spacecraft | Acquired | Size (bytes) | Cloud cover (%) |
|---|---|---:|---:|---:|
| `LC08_L2SP_144048_20250414_20250424_02_T1.tar` | Landsat 8 | 2025-04-14 | 1,023,699,456 | 15.89 |
| `LC09_L2SP_144048_20250422_20250423_02_T1.tar` | Landsat 9 | 2025-04-22 | 989,626,880 | 0.19 |
| `LC08_L2SP_144048_20250430_20250508_02_T1.tar` | Landsat 8 | 2025-04-30 | 995,352,064 | 1.49 |
| `LC09_L2SP_144048_20250508_20250513_02_T1.tar` | Landsat 9 | 2025-05-08 | 1,003,343,360 | 10.43 |

Each archive contains 27 members. To avoid repeating the same 27 names four
times, the exact member lists below use this explicit rule: **prepend the
archive's full scene prefix to each suffix**. For example, prefix
`LC08_L2SP_144048_20250414_20250424_02_T1` plus suffix `_ANG.txt` is the member
`LC08_L2SP_144048_20250414_20250424_02_T1_ANG.txt`.

The four scene prefixes are:

- `LC08_L2SP_144048_20250414_20250424_02_T1`
- `LC09_L2SP_144048_20250422_20250423_02_T1`
- `LC08_L2SP_144048_20250430_20250508_02_T1`
- `LC09_L2SP_144048_20250508_20250513_02_T1`

For **each** of those prefixes, the complete member suffix list is:

```text
_ANG.txt
_MTL.json
_MTL.txt
_MTL.xml
_QA_PIXEL.TIF
_QA_RADSAT.TIF
_SR_B1.TIF
_SR_B2.TIF
_SR_B3.TIF
_SR_B4.TIF
_SR_B5.TIF
_SR_B6.TIF
_SR_B7.TIF
_SR_QA_AEROSOL.TIF
_SR_stac.json
_ST_ATRAN.TIF
_ST_B10.TIF
_ST_CDIST.TIF
_ST_DRAD.TIF
_ST_EMIS.TIF
_ST_EMSD.TIF
_ST_QA.TIF
_ST_TRAD.TIF
_ST_URAD.TIF
_ST_stac.json
_thumb_large.jpeg
_thumb_small.jpeg
```

### Requested Landsat products

`Present` means a matching member filename exists in each TAR; it does not
certify that pixels are valid or usable.

| Product | Present in all four archives |
|---|---|
| `ST_B10` | Yes |
| `ST_QA` | Yes |
| `ST_CDIST` | Yes |
| `SR_B2` | Yes |
| `SR_B3` | Yes |
| `SR_B4` | Yes |
| `SR_B5` | Yes |
| `SR_B6` | Yes |
| `QA_PIXEL` | Yes |
| `QA_RADSAT` | Yes |

MTL cloud-cover values are metadata-level scene estimates, not an assessment of
cloud-free pixels over GHMC. In particular, the April 14 and May 8 scenes have
higher reported cloud cover than the April 22 and April 30 scenes. QA masks and
pixel-level validity have not been evaluated.

## Sentinel-2 archive

**Archive:** `data/raw/sentinel/S2B_MSIL2A_20250507T050659_N0511_R019_T44QKE_20250507T074549.SAFE.zip`  
**Product:** Sentinel-2B MSI Level-2A; sensing date 2025-05-07  
**Tile:** T44QKE  
**Members:** 95  
**ZIP CRC check:** Passed (all members)  
**Tile CRS:** EPSG:32644  
**10 m tile grid:** 10,980 × 10,980 pixels; upper-left `(199980, 2000040)`,
pixel size `(10, -10)` metres.

| Band | Present files / resolution |
|---|---|
| `B02` | 10 m, 20 m, 60 m |
| `B03` | 10 m, 20 m, 60 m |
| `B04` | 10 m, 20 m, 60 m |
| `B08` | 10 m |
| `B11` | 20 m, 60 m |
| `SCL` | 20 m, 60 m |

The 20 m/60 m versions where listed are separate resolution assets; band
presence does not verify usable pixel values, cloud/shadow coverage, or
radiometric quality. No raster pixels were sampled.

### Tile and GHMC coverage check

The tile metadata describes a 10 m projected extent of
`(199980, 1890240)–(309780, 2000040)` in EPSG:32644. The GHMC area boundary's
WGS 84 coordinate vertices, transformed to that CRS for the extent check, span
approximately `(206842, 1913641)–(247319, 1943461)` metres. All those vertices
fall within the tile extent, so T44QKE covers the GHMC area boundary extent.
This confirms spatial coverage, not cloud-free or otherwise valid pixels.

## Boundary GeoJSON files

All files are GeoJSON `FeatureCollection`s with no explicit `crs` member. Under
RFC 7946, coordinates therefore use WGS 84 longitude/latitude (CRS84). Bounds
below are calculated from coordinate values as `(min longitude, min latitude,
max longitude, max latitude)`.

| File | Features | Geometry types | Geographic bounds |
|---|---:|---|---|
| `ghmc-area.geojson` | 1 | MultiPolygon (1) | `(78.2387067, 17.2916377, 78.6223912, 17.5608321)` |
| `ghmc-wards.geojson` | 145 | Polygon (140), MultiPolygon (5) | `(78.2717512, 17.2916377, 78.6212303, 17.5608321)` |
| `ghmc-zones.geojson` | 5 | Polygon (2), MultiPolygon (3) | `(78.2387067, 17.2916377, 78.6223912, 17.5608321)` |

All three files parsed. Every feature had a geometry, names and IDs were present
and unique within each file, and rings checked were closed, at least four
positions long, and composed of numeric longitude/latitude values in valid
coordinate ranges. A full geometry-validity/self-intersection check was not run
because a geospatial geometry library is not available in the environment.

## Infrastructure

No `.pbf` or `.osm.pbf` file was found in `data/raw/infrastructure/`. The folder
contains:

- `osm-2020-02-10-v3.11_india_hyderabad.mbtiles` — 43,003,904 bytes; SQLite
  MBTiles database, metadata format `pbf`, OpenMapTiles schema version 3.11,
  2,099 tiles over zoom levels 0–14, metadata bounds
  `(78.216, 17.191, 78.727, 17.63)`.

Here `format=pbf` describes the MBTiles vector-tile payload format; the file is
not a standalone OpenStreetMap `.osm.pbf` extract. The 2020 date in the filename
also means the infrastructure data may be temporally inconsistent with the
2025 satellite acquisitions.

## Readiness at inventory time

- **Ready for controlled preprocessing setup:** expected Landsat products and
  Sentinel bands are present; the Sentinel archive passes its ZIP CRC test; the
  GHMC boundary is covered by the Sentinel tile; and all boundary files have
  plausible WGS 84 coordinates.
- **Not yet quality-certified:** no satellite raster pixels, nodata masks,
  radiometric values, cloud/shadow masks, or cross-scene alignment were checked.
  Landsat TAR member names and headers were listed without extracting files;
  TAR does not provide a per-member CRC comparable to ZIP's CRC test.
- **Infrastructure requirement outstanding:** obtain a standalone OSM PBF
  extract if later workflows specifically require one. The available MBTiles
  file may still serve as a vector-map source, subject to project needs and its
  older vintage.
- **Storage planning:** the four Landsat archives and Sentinel ZIP total about
  5.24 GB (4.88 GiB) before any extracted or derived products.

No source archives were deleted, extracted, or modified. No synthetic data or
processed imagery was created during the Phase 2 inventory.

## Phase 3 follow-up

The Phase 3 run extracted 46 selected raster assets without changing the source
archives. All 46 opened in Rasterio and overlapped GHMC in EPSG:32644. Shapely
validity checks passed for all features in the area, wards, and zones files.
The per-scene processing run produced four Landsat LST rasters, four Landsat
surface-reflectance rasters, and Sentinel NDVI/NDBI/NDWI outputs. It reported no
processing errors. Per-product valid/cloud/NoData/QA percentages and raster
dimensions are in [PREPROCESSING_REPORT.md](PREPROCESSING_REPORT.md); full
source-raster metadata are in [RASTER_VALIDATION.md](RASTER_VALIDATION.md).
