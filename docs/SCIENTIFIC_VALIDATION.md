# GREEN SHIELD scientific validation

**Generated:** 2026-11-30T10:29:06.999876+00:00
**Study area:** Greater Hyderabad Municipal Corporation (GHMC), Telangana, India
**Boundary CRS:** EPSG:32644 (WGS 84 / UTM zone 44N)
**Boundary source:** `data/raw/boundaries/ghmc-area.geojson` (RFC 7946 WGS 84)

## Validation summary

- Landsat LST scenes inspected: **4**.
- Landsat surface-reflectance scenes inspected: **4**.
- Sentinel-2 indices inspected: **3**.
- Maps generated: **12**.
- Validation/rendering errors: **0**.
- All statistics below use valid pixels whose centers fall inside GHMC; no values were removed as outliers.

## LST scale, offset, and conversion

The four source MTL JSON files were read directly. Each reports
`TEMPERATURE_MULT_BAND_ST_B10 = 0.00341802` and
`TEMPERATURE_ADD_BAND_ST_B10 = 149.0`. The implemented and independently
recomputed formula is:

`LST_C = ST_B10_DN × 0.00341802 + 149.0 − 273.15`

ST_B10 is first converted to Kelvin, then Celsius. Source DN 0, source
NoData, QA_PIXEL fill/cloud/shadow/snow, ST_QA/ST_CDIST NoData and
QA_RADSAT ST_B10 saturation are excluded. Derived rasters use float32
and NoData `-9999`; no temperature is invented or filled.

### Landsat LST summary

| Acquisition | CRS / resolution | Dimensions | Valid GHMC pixels | Valid % | Cloud/shadow % | NoData % | Min °C | Max °C | Mean °C | Median °C | p01–p99 °C | Formula max error °C | QA mismatches |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2025-04-14 | EPSG:32644 / 30 m | 1350 × 995 | 676,456 / 677,221 | 99.8870 | 0.1130 | 0.0000 | 28.981 | 54.739 | 42.676 | 42.817 | 32.450–47.664 | 0.00002775 | 0 |
| 2025-04-22 | EPSG:32644 / 30 m | 1350 × 995 | 676,254 / 677,221 | 99.8572 | 0.1428 | 0.0000 | 29.555 | 51.943 | 41.722 | 41.730 | 33.434–47.359 | 0.00002769 | 0 |
| 2025-04-30 | EPSG:32644 / 30 m | 1350 × 995 | 676,079 / 677,221 | 99.8314 | 0.1686 | 0.0000 | 30.509 | 54.240 | 42.417 | 42.543 | 34.028–47.780 | 0.00002769 | 0 |
| 2025-05-08 | EPSG:32644 / 30 m | 1350 × 995 | 656,165 / 677,221 | 96.8908 | 3.1092 | 0.0000 | 29.268 | 51.711 | 40.886 | 41.043 | 32.641–45.849 | 0.00002769 | 0 |

### Extreme-temperature investigation

| Date | Extreme | °C | Coordinates (lon, lat) | ST_B10 DN | Recomputed °C | ST_QA (raw; K uncertainty) | ST_CDIST (raw; km) | QA_PIXEL cloud/shadow/snow | ST_B10 saturation |
|---|---|---:|---|---:|---:|---|---|---|---|
| 2025-04-14 | minimum | 28.981 | 78.474502, 17.425514 | 44801 | 28.980714 | 567; 5.670 K | 34; 0.340 km | False/False/False (QA_PIXEL=21952) | no |
| 2025-04-14 | maximum | 54.739 | 78.582732, 17.351797 | 52337 | 54.738913 | 277; 2.770 K | 563; 5.630 km | False/False/False (QA_PIXEL=21824) | no |
| 2025-04-22 | minimum | 29.555 | 78.441511, 17.341911 | 44969 | 29.554941 | 600; 6.000 K | 11; 0.110 km | False/False/False (QA_PIXEL=21824) | no |
| 2025-04-22 | maximum | 51.943 | 78.582736, 17.351526 | 51519 | 51.942972 | 271; 2.710 K | 656; 6.560 km | False/False/False (QA_PIXEL=21824) | no |
| 2025-04-30 | minimum | 30.509 | 78.470889, 17.523554 | 45248 | 30.508569 | 383; 3.830 K | 72; 0.720 km | False/False/False (QA_PIXEL=21952) | no |
| 2025-04-30 | maximum | 54.240 | 78.582732, 17.351797 | 52191 | 54.239882 | 291; 2.910 K | 685; 6.850 km | False/False/False (QA_PIXEL=21824) | no |
| 2025-05-08 | minimum | 29.268 | 78.473079, 17.426309 | 44885 | 29.267828 | 636; 6.360 K | 24; 0.240 km | False/False/False (QA_PIXEL=21952) | no |
| 2025-05-08 | maximum | 51.711 | 78.257888, 17.547543 | 51451 | 51.710547 | 297; 2.970 K | 248; 2.480 km | False/False/False (QA_PIXEL=21824) | no |

The coldest/hottest valid pixel in each scene was traced back to its
source ST_B10 DN and QA_PIXEL, QA_RADSAT, ST_QA, and ST_CDIST values.
All eight extrema reproduce from the MTL scale/offset to floating-point
precision (absolute float32-storage tolerance 0.00005 °C) and have no
cloud, shadow, snow, or ST_B10 saturation flag.
ST_QA is reported as raw DN × 0.01 K; ST_CDIST is raw DN × 0.01 km.
The observed 29–55 °C range is retained: hot urban/bare surfaces are
plausible in daytime pre-monsoon Hyderabad and the inspected extrema
pass the supplied QA. This does not constitute ground-truth validation.
Several scene minima have ST_QA uncertainty around 5.7–6.4 K and are
110–340 m from the nearest cloud-distance feature. These are valid
retrievals by the supplied flags but warrant caution as possible
cloud-adjacency/high-uncertainty pixels; none were discarded.

Scene-level MTL cloud cover and GHMC cloud-mask percentage are different
quantities: the former covers the Landsat scene, while the latter is
calculated only over GHMC. The low GHMC cloud fraction is therefore not
by itself a contradiction.

## Landsat surface-reflectance validation

Each output band was independently recomputed from its source SR DN
and that scene's MTL Level-2 multiplier/additive offset. QA_PIXEL
cloud/shadow/snow/fill and QA_RADSAT saturation masks were compared
pixel-for-pixel with the output mask.

| Acquisition | CRS / resolution | Dimensions | Valid % | Cloud/shadow % | NoData % | Mask mismatches | Max formula error |
|---|---|---:|---:|---:|---:|---:|---:|
| 2025-04-14 | EPSG:32644 / 30 m | 1350 × 995 | 99.8863 | 0.1130 | 0.0000 | 0 | 0.00000000 |
| 2025-04-22 | EPSG:32644 / 30 m | 1350 × 995 | 99.8572 | 0.1428 | 0.0000 | 0 | 0.00000000 |
| 2025-04-30 | EPSG:32644 / 30 m | 1350 × 995 | 99.8311 | 0.1686 | 0.0000 | 0 | 0.00000000 |
| 2025-05-08 | EPSG:32644 / 30 m | 1350 × 995 | 96.8901 | 3.1092 | 0.0000 | 0 | 0.00000000 |

| Date | Band | MTL multiplier | MTL additive offset | Observed valid reflectance range |
|---|---|---:|---:|---:|
| 2025-04-14 | SR_B2 | 2.75e-05 | -0.2 | -0.133–0.543 |
| 2025-04-14 | SR_B3 | 2.75e-05 | -0.2 | 0.009–0.571 |
| 2025-04-14 | SR_B4 | 2.75e-05 | -0.2 | 0.017–0.555 |
| 2025-04-14 | SR_B5 | 2.75e-05 | -0.2 | 0.037–0.677 |
| 2025-04-14 | SR_B6 | 2.75e-05 | -0.2 | 0.025–0.928 |
| 2025-04-22 | SR_B2 | 2.75e-05 | -0.2 | -0.059–0.295 |
| 2025-04-22 | SR_B3 | 2.75e-05 | -0.2 | 0.042–0.395 |
| 2025-04-22 | SR_B4 | 2.75e-05 | -0.2 | 0.027–0.456 |
| 2025-04-22 | SR_B5 | 2.75e-05 | -0.2 | 0.047–0.599 |
| 2025-04-22 | SR_B6 | 2.75e-05 | -0.2 | 0.029–1.049 |
| 2025-04-30 | SR_B2 | 2.75e-05 | -0.2 | -0.155–0.341 |
| 2025-04-30 | SR_B3 | 2.75e-05 | -0.2 | -0.046–0.509 |
| 2025-04-30 | SR_B4 | 2.75e-05 | -0.2 | -0.035–0.591 |
| 2025-04-30 | SR_B5 | 2.75e-05 | -0.2 | 0.041–1.012 |
| 2025-04-30 | SR_B6 | 2.75e-05 | -0.2 | 0.029–1.237 |
| 2025-05-08 | SR_B2 | 2.75e-05 | -0.2 | -0.129–0.470 |
| 2025-05-08 | SR_B3 | 2.75e-05 | -0.2 | 0.007–0.537 |
| 2025-05-08 | SR_B4 | 2.75e-05 | -0.2 | 0.006–0.673 |
| 2025-05-08 | SR_B5 | 2.75e-05 | -0.2 | 0.037–0.722 |
| 2025-05-08 | SR_B6 | 2.75e-05 | -0.2 | 0.022–1.208 |

## Sentinel-2 reflectance and index validation

The SAFE metadata reports Processing Baseline 05.11,
`BOA_QUANTIFICATION_VALUE = 10000`, and `BOA_ADD_OFFSET = -1000` for
each selected spectral band. The applied formula is
`reflectance = (DN + BOA_ADD_OFFSET) / BOA_QUANTIFICATION_VALUE`.
Offsets are mapped through `Spectral_Information.bandId` to the
physical bands in the SAFE metadata; offsets are applied before index
calculation.

| Index | Formula | Bands | Grid / dimensions | Valid % | Cloud/shadow % | NoData % | Other QA % | Min | Max | Mean | Median | Zero/nonpositive denominator | Out-of-domain masked | Formula max error | QA mismatches |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| NDVI | `(B08 - B04) / (B08 + B04)` | B08 / B04 | EPSG:32644 / 20 m; 2024 × 1492 | 96.7427 | 2.1347 | 0.0000 | 1.1227 | -1.000 | 1.000 | 0.307 | 0.239 | 6,132 | 8,258 | 0.00000000 | 0 |
| NDBI | `(B11 - B08) / (B11 + B08)` | B11 / B08 | EPSG:32644 / 20 m; 2024 × 1492 | 97.2496 | 2.1347 | 0.0000 | 0.6158 | -0.765 | 1.000 | 0.015 | 0.036 | 3,356 | 2,874 | 0.00000000 | 0 |
| NDWI | `(B03 - B08) / (B03 + B08)` | B03 / B08 | EPSG:32644 / 20 m; 2024 × 1492 | 97.1830 | 2.1347 | 0.0000 | 0.6823 | -1.000 | 1.000 | -0.360 | -0.317 | 5,440 | 2,155 | 0.00000000 | 0 |

### Index endpoint inspection

| Index | Extreme | Value | Coordinates (lon, lat) | First-band reflectance | Second-band reflectance | Denominator |
|---|---|---:|---|---:|---:|---:|
| NDVI | minimum | -1.000000 | 78.328334, 17.481135 | 0.000000 | 0.003025 | 0.003025 |
| NDVI | maximum | 1.000000 | 78.329541, 17.501561 | 0.255375 | 0.000000 | 0.255375 |
| NDBI | minimum | -0.764609 | 78.406146, 17.342358 | 0.021500 | 0.161175 | 0.182675 |
| NDBI | maximum | 1.000000 | 78.328334, 17.481135 | 0.044100 | 0.000000 | 0.044100 |
| NDWI | minimum | -1.000000 | 78.535066, 17.476583 | 0.000000 | 0.380850 | 0.380850 |
| NDWI | maximum | 1.000000 | 78.328334, 17.481135 | 0.015125 | 0.000000 | 0.015125 |

The equations use B08/B04 for NDVI, B11/B08 for NDBI and B03/B08 for
the green–NIR NDWI variant. The 10 m reflectance assets are averaged
onto the native 20 m B11/SCL grid; this is the documented spatial
aggregation, not an upsampled 10 m index. A non-positive or near-zero
denominator and any result outside [-1, 1] are masked rather than
clipped. Their counts are reported above. Indices are unitless.

SCL classes 2 and 3 are masked as shadow; classes 8–10 are cloud/cirrus.
Under Processing Baseline 05.11, class 2 is CAST_SHADOW; class 7 is
unclassified and is treated as other QA, not as cloud. Class 0 is
NoData; classes 1 and 11 and unknown classes are also other QA.
No valid output pixel overlaps the cloud/shadow or class-7 masks.
Exact index endpoints occur only in small counts (NDVI: 2 at -1 and 20 at +1; NDBI: 0 at -1 and 5 at +1; NDWI: 2 at -1 and 4 at +1);
the inspected extrema have a zero reflectance in one band after the
baseline offset, not a zero denominator. They are retained because
their denominator is positive and the computed ratio is within [-1,1].

## Spatial and visualization quality control

- Projected GHMC bounds (EPSG:32644): `(206841.78, 1913640.6, 247318.87, 1943460.8)`.
- Geographic GHMC bounds (WGS 84 lon/lat): `(78.238443, 17.289152, 78.622969, 17.563339)`.
- Every validated raster is EPSG:32644 and its footprint covers the GHMC boundary extent.
- Every output has valid pixels only at pixel centers inside GHMC; all outside pixels remain NoData.
- Maps use the same projected GHMC extent and the source GeoTIFF transforms, with the GHMC polygon overlaid. Axes are labelled in UTM kilometres.
- No basemap or synthetic/background satellite imagery is used. NoData/outside-AOI is shown as a neutral background.
- Landsat maps use a shared temperature scale; index maps use a shared [-1, 1] scale.

### Generated maps

- `data/processed/visualizations/lst_2025-04-14.png`
- `data/processed/visualizations/lst_2025-04-22.png`
- `data/processed/visualizations/lst_2025-04-30.png`
- `data/processed/visualizations/lst_2025-05-08.png`
- `data/processed/visualizations/ndvi_2025-05-07.png`
- `data/processed/visualizations/ndbi_2025-05-07.png`
- `data/processed/visualizations/ndwi_2025-05-07.png`
- `data/processed/visualizations/landsat_cloud_mask_2025-04-14.png`
- `data/processed/visualizations/landsat_cloud_mask_2025-04-22.png`
- `data/processed/visualizations/landsat_cloud_mask_2025-04-30.png`
- `data/processed/visualizations/landsat_cloud_mask_2025-05-08.png`
- `data/processed/visualizations/satellite_analysis_overview.png`

## Validation limitations and scientific caveats

- QA masks and metadata checks establish internal consistency, not accuracy against ground thermometers, reference reflectance, or independent cloud labels.
- Landsat scene cloud percentages in MTL are scene-wide metadata; this report separately measures mask classes over GHMC.
- The four Landsat acquisitions are on different dates and have different clear-pixel coverage. Their values must not be interpreted as a same-day composite or direct temporal trend without accounting for acquisition conditions.
- LST is the USGS Level-2 surface-temperature retrieval; no additional emissivity/atmospheric correction or custom uncertainty threshold was applied. ST_QA uncertainty values at the extrema are disclosed above.
- The Landsat surface-reflectance table includes negative values and values above 1 after the product's MTL linear scale/offset. They were preserved, not clipped; interpret these atmospheric-correction outputs with care in downstream models.
- Reflectance is the Level-2 product's BOA reflectance. The finite index-domain/denominator screen masks mathematically unstable ratios; it does not repair negative reflectance.
- Sentinel's 10 m-to-20 m averaging and 20 m SCL grid limit index spatial detail to 20 m. No resampling was used for Landsat.
- The Sentinel acquisition is 2025-05-07, while the nearest Landsat scenes are 2025-04-30 and 2025-05-08; those sensors/dates are not temporally identical.
- The boundary is a GHMC-area GeoJSON and maps show the municipal area only; they do not imply spatial coverage outside that polygon.

## Processing errors

None.

## References

- USGS, [Landsat Collection 2 Level-2 Science Products](https://www.usgs.gov/landsat-missions/landsat-collection-2-level-2-science-products) — Level-2 scale/offset metadata and product semantics.
- Copernicus Sentinel-2, [S2 Processing](https://sentiwiki.copernicus.eu/web/s2-processing) — Processing Baseline 05.11 and SCL class 2 CAST_SHADOW change.
- Local source/product metadata: Landsat scene MTL JSON and Sentinel SAFE `MTD_MSIL2A.xml` / `MTD_TL.xml`.
