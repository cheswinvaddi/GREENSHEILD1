# Phase 6 — Urban heat island hotspot analysis

## Scope and interpretation

- Study area: GHMC, Hyderabad, Telangana.
- Input: four validated Landsat 8/9 Collection 2 Level-2 LST scenes acquired on 2025-04-14, 2025-04-22, 2025-04-30 and 2025-05-08.
- Observation period: 24 days. These are four pre-monsoon snapshots, not a climatology or long-term temperature trend.
- Temperature is satellite-retrieved **land surface temperature (LST)** in °C; it is not atmospheric or near-surface air temperature.
- Scene-relative hotspot maps identify warm pixels within each GHMC scene. They do not measure an absolute urban-versus-rural heat island intensity against an external rural reference.
- The land-cover comparison uses the Phase 5 2025-05-07 map. Its bare-land precision is 0.066 and agricultural-land precision is 0.213; temperature distributions by class are exploratory.

## Method and thresholds

For each acquisition, calculate the mean and population standard deviation over valid GHMC pixel centres. The anomaly is `LST - scene_mean`; the standardized anomaly is `z = (LST - scene_mean) / scene_population_standard_deviation`. No valid temperatures are imputed or outlier-trimmed.

| Category | Scene-relative threshold |
|---|---|
| 1 — Below scene mean (z < 0) | z < 0 |
| 2 — Near scene mean (0 <= z < 1) | 0 <= z < 1 |
| 3 — Hotspot (1 <= z < 1.5) | 1 <= z < 1.5 |
| 4 — High hotspot (1.5 <= z < 2) | 1.5 <= z < 2 |
| 5 — Extreme hotspot (z >= 2) | z >= 2 |

The binary hotspot threshold is **z ≥ 1.0**. Hotspot areas use 30 m × 30 m pixel areas and are reported both as a share of valid pixels and relative to the projected GHMC polygon. Invalid/cloud pixels and pixels outside GHMC remain NoData.

All four LST scenes have the same EPSG:32644, 30 m transform, shape (1350 × 995), so temporal masks are compared directly without resampling. The 20 m Phase 5 categorical map is transferred to the 30 m Landsat grid using nearest neighbour for class summaries only.

## Scene statistics and hotspot area

| Date | Valid pixels (% GHMC) | Masked/invalid (% GHMC) | Mean °C | Median °C | SD °C | Min–max °C | Hotspot threshold °C | Hotspot area km² | Hotspot % valid |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2025-04-14 | 676,456 (99.89%) | 0.11% | 42.68 | 42.82 | 2.44 | 28.98–54.74 | 45.12 | 70.73 | 11.62% |
| 2025-04-22 | 676,254 (99.86%) | 0.14% | 41.72 | 41.73 | 2.36 | 29.55–51.94 | 44.09 | 79.46 | 13.06% |
| 2025-04-30 | 676,079 (99.83%) | 0.17% | 42.42 | 42.54 | 2.49 | 30.51–54.24 | 44.90 | 82.30 | 13.53% |
| 2025-05-08 | 656,165 (96.89%) | 3.11% | 40.89 | 41.04 | 2.36 | 29.27–51.71 | 43.24 | 79.38 | 13.44% |

Hotspot-area percentages in the final column use each scene's valid GHMC pixel count. Area relative to the GHMC polygon can be slightly affected by raster pixel-centre inclusion at the boundary.

## Extreme values and inherited QA concerns

The Phase 4 validation traced the minimum and maximum from each scene back to ST_B10 and independently recomputed the temperatures. The inspected extrema had no QA_PIXEL cloud, shadow, or snow flags and no ST_B10 saturation flag; the observed range of roughly 29–55 °C was retained without trimming. That validation also found several scene minima with ST_QA uncertainty around 5.7–6.4 K and only 110–340 m from the nearest cloud-distance feature. These otherwise QA-valid pixels warrant caution and may have elevated retrieval uncertainty. See [the Phase 4 scientific validation](SCIENTIFIC_VALIDATION.md) for the per-date source-DN and QA evidence.

## Persistence and date-to-date overlap

Persistent means a pixel is a hotspot on at least 3 of 4 acquisitions **and has valid LST on all four dates**. The all-date common-valid area is 589.39 km²; 47.20 km² meet the persistence rule (8.01% of common-valid pixels).

| Date A | Date B | Common valid pixels | Intersection km² | Union km² | Jaccard |
|---|---|---:|---:|---:|---:|
| 2025-04-14 | 2025-04-22 | 675,669 | 50.57 | 99.62 | 0.508 |
| 2025-04-14 | 2025-04-30 | 675,480 | 44.10 | 108.93 | 0.405 |
| 2025-04-14 | 2025-05-08 | 655,668 | 36.09 | 110.63 | 0.326 |
| 2025-04-22 | 2025-04-30 | 675,390 | 34.12 | 127.64 | 0.267 |
| 2025-04-22 | 2025-05-08 | 655,586 | 29.80 | 123.38 | 0.242 |
| 2025-04-30 | 2025-05-08 | 655,668 | 43.56 | 116.95 | 0.372 |

Pairwise Jaccard is hotspot intersection divided by hotspot union, computed only where both dates have valid LST. These comparisons describe spatial overlap across this short acquisition window, not persistence over seasons or years.

## LST and date-matched spectral-index correlations

Pearson correlations use each Landsat scene's own surface-reflectance bands and LST on the same 30 m grid and acquisition date. NDVI uses SR_B5/SR_B4, NDBI uses SR_B6/SR_B5, and NDWI uses the green–NIR SR_B3/SR_B5 variant. Denominators must be positive and ratios must fall within [-1, 1]. Only valid paired pixels are included.

| Date | Index | Pearson r | Valid pixel pairs |
|---|---|---:|---:|
| 2025-04-14 | NDVI | -0.2733 | 676,451 |
| 2025-04-14 | NDBI | 0.7220 | 676,451 |
| 2025-04-14 | NDWI | 0.1165 | 676,451 |
| 2025-04-22 | NDVI | -0.3342 | 676,254 |
| 2025-04-22 | NDBI | 0.7062 | 676,254 |
| 2025-04-22 | NDWI | 0.1808 | 676,254 |
| 2025-04-30 | NDVI | -0.3189 | 676,076 |
| 2025-04-30 | NDBI | 0.6273 | 676,077 |
| 2025-04-30 | NDWI | 0.1799 | 676,076 |
| 2025-05-08 | NDVI | -0.3818 | 656,160 |
| 2025-05-08 | NDBI | 0.6350 | 656,160 |
| 2025-05-08 | NDWI | 0.2750 | 656,160 |

The already-processed Sentinel indices are from 2025-05-07 and are not used for these date-matched correlations; Landsat surface reflectance provides same-date predictors for each LST scene. Correlation does not imply causation and does not control for land-cover, moisture, weather, or acquisition effects.

## LST distributions by Phase 5 land-cover class

The Phase 5 20 m class map is transferred to the 30 m Landsat grid with nearest-neighbour sampling. Class values are model predictions, not field observations. The Phase 5 report documents a four-year WorldCover training-label offset and weak precision for bare land and agriculture; these summaries inherit those uncertainties. Classified map pixels cover 96.61% of GHMC pixel centres; unclassified or uncovered pixels remain excluded rather than being edge-filled.

| Date | Land-cover class | Pixels | Mean °C | Median °C | P10–P90 °C |
|---|---|---:|---:|---:|---:|
| 2025-04-14 | Built-up | 316,612 | 42.95 | 42.86 | 41.11–44.94 |
| 2025-04-14 | Vegetation | 144,046 | 41.83 | 41.86 | 39.01–44.57 |
| 2025-04-14 | Water | 6,778 | 32.27 | 30.41 | 29.40–37.94 |
| 2025-04-14 | Bare land | 102,812 | 43.32 | 43.27 | 41.17–45.72 |
| 2025-04-14 | Agricultural land | 83,576 | 43.39 | 43.60 | 40.33–46.53 |
| 2025-04-22 | Built-up | 316,628 | 41.98 | 41.82 | 40.17–44.06 |
| 2025-04-22 | Vegetation | 144,093 | 40.82 | 40.72 | 37.98–43.80 |
| 2025-04-22 | Water | 6,735 | 33.06 | 31.46 | 30.58–37.88 |
| 2025-04-22 | Bare land | 102,815 | 42.47 | 42.25 | 40.28–45.18 |
| 2025-04-22 | Agricultural land | 83,423 | 42.22 | 42.09 | 39.16–45.72 |
| 2025-04-30 | Built-up | 316,591 | 42.71 | 42.68 | 40.38–45.08 |
| 2025-04-30 | Vegetation | 143,965 | 41.51 | 41.60 | 38.56–44.32 |
| 2025-04-30 | Water | 6,725 | 33.99 | 32.51 | 31.42–38.74 |
| 2025-04-30 | Bare land | 102,800 | 42.91 | 42.94 | 40.26–45.53 |
| 2025-04-30 | Agricultural land | 83,537 | 42.83 | 43.06 | 39.13–46.14 |
| 2025-05-08 | Built-up | 308,234 | 41.53 | 41.54 | 39.34–43.73 |
| 2025-05-08 | Vegetation | 140,127 | 39.68 | 39.64 | 37.01–42.34 |
| 2025-05-08 | Water | 6,146 | 32.32 | 31.05 | 29.82–37.00 |
| 2025-05-08 | Bare land | 99,203 | 41.35 | 41.34 | 38.78–43.89 |
| 2025-05-08 | Agricultural land | 81,172 | 40.84 | 40.84 | 37.93–43.79 |

## Visualizations

- Four scene heat-intensity maps: `data/processed/visualizations/heat_intensity_YYYY-MM-DD.png`.
- Four-scene overview: [urban_heat_overview.png](../data/processed/visualizations/urban_heat_overview.png).
- Persistent hotspot map: [persistent_hotspots.png](../data/processed/visualizations/persistent_hotspots.png).
- Date-matched correlation heatmap: [lst_index_correlations.png](../data/processed/visualizations/lst_index_correlations.png).
- Land-cover temperature distributions: [lst_landcover_distributions.png](../data/processed/visualizations/lst_landcover_distributions.png).

## Outputs and scientific limitations

- Float anomaly/z-score GeoTIFFs, five-class intensity GeoTIFFs, binary hotspot GeoTIFFs, persistence-frequency and persistent-hotspot GeoTIFFs are in `data/processed/urban_heat/`.
- GeoTIFF outputs use EPSG:32644 and the native Landsat 30 m grid; source NoData, cloud-masked pixels and pixels outside GHMC remain NoData.
- Scene-relative thresholds are statistical descriptions, not universal physiological or regulatory heat thresholds.
- Four observations spanning 24 days cannot establish long-term warming, trends, seasonal climatology, causal effects, or the frequency of heat events.
- Satellite LST represents radiometric surface temperature at overpass; it can differ substantially from human-height air temperature and depends on surface emissivity and conditions.
- Land-cover class comparisons and their area interpretation are limited by the Phase 5 model's weak bare-land and agricultural precision. No causal inference is made from the correlations.

Machine-readable statistics and comparison tables are saved in `data/processed/urban_heat/analysis_metrics.json` and the adjacent CSV files. The original validated Phase 3–5 rasters, reports and visualizations are not modified.
