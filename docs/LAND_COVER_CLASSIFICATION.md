# Phase 5 — Land-cover classification

## Data and method

- **Study area:** GHMC, Hyderabad, Telangana.
- **Predictor image:** Sentinel-2B Level-2A acquired 2025-05-07.
- **Reference labels:** ESA WorldCover 10 m 2021 v200, tile N15E078; CC BY 4.0.
- **Temporal limitation:** the reference map predates the Sentinel image by four years. Land-cover changes can create label disagreement; the 2021 labels are not contemporaneous field observations.
- **Grid:** 20 m, EPSG:32644; source 10 m bands are averaged to the validated native 20 m Sentinel index grid.
- **Features:** B02_reflectance, B03_reflectance, B04_reflectance, B08_reflectance, B11_reflectance, NDVI, NDBI, NDWI.
- **Model:** Random Forest with 300 trees, square-root feature sampling, minimum leaf size 2, balanced subsampling and fixed seed.
- **Spatial split:** disjoint 1 km projected blocks; 379,857 reference-labelled validation pixels across 188 holdout blocks.
- **Training sample:** 5,000 reference-labelled pixels per class, sampled only from training blocks (25,000 total); validation uses all eligible reference-labelled pixels in its spatial blocks.
- **Masking:** Sentinel SCL clear land/water classes 4, 5 and 6; clouds, shadows, snow/ice, defective/unclassified classes, invalid feature pixels and pixels outside GHMC are NoData.

### ESA WorldCover class mapping

| Project class | ESA WorldCover 2021 codes |
|---|---|
| Built-up | 50 |
| Vegetation | 10, 20, 30, 90, 95, 100 |
| Water | 80 |
| Bare land | 60 (bare/sparse vegetation) |
| Agricultural land | 40 (cropland) |

The map's 10 m categorical labels are transferred to the 20 m projected grid with nearest-neighbour sampling. This retains a real reference class at each target pixel centre; it does not invent labels.

## Spatial holdout comparison

- Overall accuracy against spatially held-out ESA reference labels: **0.6569**.
- Balanced accuracy against reference: **0.6706**.
- Macro F1: **0.5219**.
- Weighted F1: **0.7204**.
- Cohen's kappa: **0.4491**.

These figures quantify agreement with a held-out spatial portion of the same ESA WorldCover 2021 product used for training. They are **not independent ground-truth accuracy estimates**. No contemporaneous field survey or separately sourced validation labels were available.

### Confusion matrix

Rows are ESA reference classes; columns are predicted classes.

| Reference / predicted | Built-up | Vegetation | Water | Bare land | Agricultural land |
|---|---:|---:|---:|---:|---:|
| Built-up | 168907 | 18806 | 104 | 42139 | 11178 |
| Vegetation | 8564 | 63976 | 512 | 9748 | 29826 |
| Water | 24 | 32 | 1489 | 115 | 82 |
| Bare land | 1585 | 208 | 175 | 3843 | 607 |
| Agricultural land | 871 | 3216 | 78 | 2458 | 11314 |

### Per-class metrics

| Class | Holdout support | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| Built-up | 241,134 | 0.9386 | 0.7005 | 0.8022 |
| Vegetation | 112,626 | 0.7419 | 0.5680 | 0.6434 |
| Water | 1,742 | 0.6315 | 0.8548 | 0.7263 |
| Bare land | 6,418 | 0.0659 | 0.5988 | 0.1188 |
| Agricultural land | 17,937 | 0.2134 | 0.6308 | 0.3190 |

Bare-land precision is low, and agricultural-land precision is limited; both classes are substantially overpredicted relative to their WorldCover holdout frequency. These class-level results restrict the map to exploratory use until the model is improved and validated against contemporary independent reference data.

Machine-readable metrics are in [evaluation_metrics.json](../data/processed/land_cover/evaluation_metrics.json) and [class_metrics.csv](../data/processed/land_cover/class_metrics.csv).

## Predicted area

Classified area: **589.52 km²** (96.72% of the 609.48 km² projected GHMC polygon area). Percentages below use only classified pixels as their denominator.

| Class | Area (km²) | Percent of classified area |
|---|---:|---:|
| Built-up | 284.98 | 48.34% |
| Vegetation | 129.99 | 22.05% |
| Water | 6.27 | 1.06% |
| Bare land | 92.75 | 15.73% |
| Agricultural land | 75.53 | 12.81% |

![GHMC land-cover classification](../data/processed/visualizations/land_cover_2025-05-07.png)

## Outputs and limitations

- Classified raster: [land_cover_2025-05-07.tif](../data/processed/land_cover/land_cover_2025-05-07.tif), EPSG:32644, 20 m, class-code NoData 0.
- Visualization: [land_cover_2025-05-07.png](../data/processed/visualizations/land_cover_2025-05-07.png).
- Confusion matrix, class metrics and area totals are saved beside the raster in `data/processed/land_cover/`.
- WorldCover class 60 combines bare ground and sparse vegetation; class 40 is broad cropland. The five project classes inherit those source definitions and are not finer distinctions.
- The reported area is planar pixel area in the EPSG:32644 grid. Cloud/shadow/invalid feature pixels and unmapped ESA classes remain NoData and are not counted as a class.
- Area shares are model estimates, not measured land-cover totals. Given the weak bare-land and agricultural precision, they should not be used as authoritative statistics.
- Results are a preliminary model/reference agreement assessment, not a substitute for contemporary field validation.

## Source and attribution

Zanaga et al. (2022), *ESA WorldCover 10 m 2021 v200*, [doi:10.5281/zenodo.7254221](https://doi.org/10.5281/zenodo.7254221). Licensed CC BY 4.0. Map attribution: © ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium.
