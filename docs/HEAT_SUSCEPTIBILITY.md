# Phase 7 — Urban heat susceptibility assessment

## Purpose and interpretation

This is an exploratory, GIS-based **environmental heat-susceptibility screening index** for GHMC. It combines remotely sensed surface temperature, spectral indicators, a predicted land-cover map, and four-date hotspot frequency. It is **not a human heat-risk prediction model**, does not predict illness or individual exposure, and is not ground-truth validated. It is not a forecast or a causal estimate.

No population, age, health, housing, access to cooling, humidity, shade-at-person-height, or air-temperature observations are included. Consequently, the map must not be interpreted as measured human risk or as a substitute for field or public-health validation.

## Inputs and common grid

- Landsat 8/9 Collection 2 Level-2 LST: 2025-04-14, 2025-04-22, 2025-04-30 and 2025-05-08; native 30 m EPSG:32644.
- Sentinel-2 NDVI, NDBI and NDWI: 2025-05-07; source 20 m EPSG:32644. The indices already include the product baseline reflectance scaling and QA masking documented in Phase 4.
- Phase 5 land-cover classification: 2025-05-07, source 20 m EPSG:32644; NoData classes remain excluded.
- Phase 6 hotspot-frequency raster: values 0–4 on the 30 m Landsat EPSG:32644 grid; NoData remains excluded.
- Analysis grid: native Landsat 30 m; no LST or persistence resampling. Continuous Sentinel indices use bilinear interpolation to align 20 m pixels with the 30 m grid; categorical land cover uses nearest neighbour. These choices preserve continuous versus categorical semantics; source gaps are not edge-filled.
- Every output pixel requires valid LST percentile information on at least three of four dates and valid values for all five other indicators. Pixels outside GHMC or missing any required input are NoData, not zero susceptibility.

Sentinel indices and land cover are from 2025-05-07, while Landsat LST spans 2025-04-14 to 2025-05-08. The composite therefore mixes dates separated by up to 23 days and assumes these surface indicators are adequate contextual covariates over that interval.

## Normalization and weighted overlay

For each Landsat acquisition, valid GHMC LST values are converted to empirical percentile ranks within that scene. Pixelwise ranks are averaged only when at least three dates are valid. This avoids combining raw temperature levels from different overpasses, but makes the LST component relative to GHMC and that scene's spatial distribution; it is not an absolute heat threshold.

Each Sentinel continuous index is aligned to the Landsat grid, clipped to the GHMC pixel-centre mask, and linearly scaled between its valid 2nd and 98th percentiles. Values below/above those limits are clipped to 0/1 to reduce isolated-extreme influence. NDVI and NDWI are inverted because higher greenness and green–NIR moisture/water response are treated as relatively protective; NDBI is not inverted. Land-cover scores are ordinal design assumptions; hotspot frequency is divided by four.

The final score is the weighted sum of six normalized indicators:

`S = 0.35·LSTrank + 0.20·(1−NDVInorm) + 0.15·NDBInorm + 0.10·(1−NDWInorm) + 0.10·LandCoverScore + 0.10·(HotspotCount/4)`

Weights sum to 1.0. They are transparent expert-informed starting weights, not weights fitted to independent observations or elicited through a validated stakeholder process. NDBI, land cover, and LST are not statistically independent; the weights reduce but do not remove potential double-counting.

| Indicator | Normalized component | Weight | Rationale |
|---|---|---:|---|
| Landsat LST | Mean of four per-scene within-GHMC percentile ranks; requires ≥3 valid dates | 0.35 | Direct thermal evidence receives the largest weight; per-scene ranks reduce over-interpretation of date-to-date absolute differences. |
| NDVI | Inverted robust 2nd–98th percentile scale | 0.20 | Lower vegetation greenness is treated as less cooling potential; Sentinel observation is one date. |
| NDBI | Robust 2nd–98th percentile scale | 0.15 | Higher built-up spectral response is a built-surface indicator; overlaps conceptually with land cover and is therefore not dominant. |
| NDWI | Inverted robust 2nd–98th percentile scale | 0.10 | Lower green–NIR moisture/water response is treated as less cooling potential; this is a spectral proxy, not measured soil moisture. |
| Land cover | Predefined ordinal class scores, 0–1 | 0.10 | Adds interpretable surface context but is down-weighted because Phase 5 bare-land and agricultural precision is weak. |
| Persistent hotspot frequency | Frequency / 4 | 0.10 | Adds repeated-hotspot evidence while avoiding treating four dates as a long-term climatology. |

### Land-cover ordinal score assumptions

| Phase 5 class | Score | Interpretation |
|---|---:|---|
| Built-up | 1.00 | Highest relative surface susceptibility assumption. |
| Vegetation | 0.20 | Lower relative susceptibility due to potential shade/evapotranspiration; no canopy structure is measured. |
| Water | 0.00 | Lowest surface susceptibility assumption; this does not represent nearby population exposure. |
| Bare land | 0.80 | High relative susceptibility assumption for exposed, dry surfaces. |
| Agricultural land | 0.40 | Intermediate assumption; crop cover and moisture vary and are not directly measured. |

The Phase 5 assessment reported bare-land precision 0.0659 and agricultural-land precision 0.2134. Land cover has only 0.10 overlay weight; its ordinal scores and resulting contribution remain uncertain. Phase 5 metrics are agreement with a spatial holdout of ESA WorldCover 2021, not independent contemporary ground truth.

## Susceptibility categories and area

The score is bounded to [0, 1]. Equal-width score intervals create five transparent categories; these are index bins, not calibrated hazard or health thresholds.

| Category | Score interval |
|---|---|
| Very Low | [0.0, 0.2) |
| Low | [0.2, 0.4) |
| Moderate | [0.4, 0.6) |
| High | [0.6, 0.8) |
| Very High | [0.8, 1.0] |

Valid overlay area is 570.75 km² (93.64% of GHMC pixel centres); 93.64% of projected GHMC polygon area is represented by valid 30 m pixels. Area uses the projected pixel determinant (0.0009 km²/pixel).

| Category | Score interval | Area (km²) | % assessed area | % GHMC polygon |
|---|---|---:|---:|---:|
| Very Low | [0.0, 0.2) | 19.02 | 3.33% | 3.12% |
| Low | [0.2, 0.4) | 100.60 | 17.63% | 16.51% |
| Moderate | [0.4, 0.6) | 263.72 | 46.21% | 43.27% |
| High | [0.6, 0.8) | 169.61 | 29.72% | 27.83% |
| Very High | [0.8, 1.0] | 17.80 | 3.12% | 2.92% |

Percent of assessed area uses only valid overlay pixels. The separate GHMC-polygon percentage uses the full projected GHMC area as its denominator, so category percentages need not sum to 100% in that column. Raster pixel-centre inclusion creates small boundary-area differences.

### Component scaling summary

| Component | Scaling limits / range | Valid pixels after alignment | Mean component score on overlay mask |
|---|---|---:|---:|
| lst_percentile | empirical within-scene percentile rank: 0–1 | 675,921 | 0.4992 |
| low_ndvi | p2–p98 values: 0.00794–0.85382 | 654,345 | 0.6460 |
| ndbi | p2–p98 values: -0.28370–0.18415 | 657,782 | 0.6454 |
| low_ndwi | p2–p98 values: -0.81336–-0.05164 | 657,355 | 0.4064 |
| land_cover | class ordinal mapping: 0–1 | 654,235 | 0.7062 |
| hotspot_frequency | frequency divided by 4: 0–1 | 654,883 | 0.1221 |

The overall score distribution on the assessed mask has mean 0.5242, median 0.5362, and 5th–95th percentiles 0.2206–0.7763.

## Ward-level summaries and boundary coverage

The existing GHMC ward file contains 145 valid, non-overlapping ward polygons in EPSG:4326. After clipping to GHMC, their union covers 549.87 km², or 90.22% of GHMC; approximately 59.61 km² has no ward polygon in this input. The source feature timestamps range from 2017-12-29T18:24:33+00:00 to 2018-01-03T13:15:24+00:00. Ward summaries and the choropleth cover only existing ward polygons; missing ward coverage is not assigned or imputed.

The CSV reports per ward: boundary and rasterized areas, valid assessed area, raster coverage, mean/median score, and area and percent in every susceptibility category. Ward category percentages use valid overlay pixels within that ward as the denominator.

## Maps and outputs

- `susceptibility_score_map.png`: continuous 0–1 score for GHMC.
- `susceptibility_classes_map.png`: five categories with ward outlines.
- `ward_susceptibility_map.png`: mean score by available ward polygon.
- `susceptibility_score.tif`: one-band float32 score, NoData −9999.
- `susceptibility_class.tif`: one-band uint8 class codes 1–5, NoData 255.
- `susceptibility_components.tif`: six normalized indicator bands.
- `susceptibility_area_summary.csv`, `ward_susceptibility_summary.csv`, and `susceptibility_summary.json`: class, ward, scaling, and QC metrics.

All rasters use EPSG:32644 and the native 30 m Landsat grid. Source archives and all Phase 1–6 outputs are preserved.

## Limitations and validation status

- This weighted overlay is not ground-truth validated. No independent surface-temperature or susceptibility labels were supplied.
- The weights, percentile scaling and land-cover ordinal values are design assumptions. Alternative weights or percentile limits can change rankings and class areas; no sensitivity/robustness study is implied by this single configuration.
- Four Landsat observations span only 24 days and are snapshots, not a climatology or long-term trend. The persistence frequency is based on these four dates only.
- LST is land-surface temperature, not air temperature. The score does not represent human exposure, vulnerability, or health risk.
- Sentinel indices and land cover are from one May 7 acquisition and the overlay includes inputs from dates up to 23 days apart.
- NDVI, NDBI, NDWI, LST and predicted land cover can be correlated or redundant. A linear weighted sum does not account for interactions.
- Phase 5 weak bare-land/agricultural precision, WorldCover's four-year label offset, and the 2017–2018-era incomplete ward coverage limit interpretation.

Automated checks verified score recomputation from normalized components and weights, category thresholds, EPSG:32644/30 m georeferencing, NoData masks, area totals, ward row counts, and visualization integrity. These are implementation/output checks, not scientific ground-truth validation.
