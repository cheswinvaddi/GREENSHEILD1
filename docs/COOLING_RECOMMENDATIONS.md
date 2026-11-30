# Phase 8 — Urban cooling recommendation screening

## Purpose and interpretation

This phase produces a transparent, rule-based **screening of potential cooling interventions** for GHMC, Hyderabad. Recommendations are evidence flags for planning and field review; they do not identify confirmed available land, engineering designs, parcel selections, or proof of intervention effectiveness. No temperature reduction is predicted or guaranteed.

The Phase 7 output is an exploratory environmental surface heat-susceptibility index. It is not ground-truth validated and is not a human heat-risk model. Landsat measures land-surface temperature (LST), not atmospheric air temperature. The hotspot-frequency input represents four Landsat observations between 2025-04-14 and 2025-05-08, a 24-day period; it does not establish a climatology or long-term trend.

## Input data and alignment

- Susceptibility score, category and normalized component stack: Phase 7, EPSG:32644, native 30 m Landsat grid.
- Hotspot frequency: Phase 6, 0–4 observations, aligned to the 30 m grid.
- Land cover: Phase 5 prediction from Sentinel-2 on 2025-05-07, source 20 m EPSG:32644, transferred by nearest-neighbour sampling to the 30 m analysis grid. No continuous raster is resampled by this phase.
- NDVI, NDBI and NDWI: the normalized Phase 7 component stack, derived from Sentinel-2 on 2025-05-07. Lower-NDVI, NDBI and lower-NDWI risk components are on [0, 1].
- Ward boundaries: 145 source polygons, EPSG:4326, clipped to GHMC before raster summaries. Ward footprints cover 90.22% of the GHMC polygon; unassigned areas remain explicitly unassigned.

The common assessed mask contains 634,167 pixels (570.75 km²; 93.64% of GHMC raster pixel centres). NoData and pixels outside GHMC are excluded, not treated as zero.

## Rule-based screening criteria

The candidate mask for site-oriented surface screening requires all of:

1. Phase 7 category **High** or **Very High** (classes 4 or 5).
2. Phase 6 hotspot frequency of at least **2 of 4 dates**.
3. Predicted Phase 5 built-up cover for tree, corridor, and permeable-surface evidence.

Normalized Phase 7 component thresholds are design rules, not calibrated ecological limits:

| Indicator rule | Screening interpretation |
|---|---|
| `low_ndvi ≥ 0.65` | Relatively low vegetation greenness in the Phase 7 robust-normalized scale; used with built-up and heat evidence. |
| `ndbi ≥ 0.65` | Relatively high normalized built-surface response; required for roof and permeable-surface ward evidence. |
| `low_ndwi ≥ 0.65` | Relatively low green–NIR moisture/water response; combined with built-up and heat evidence for permeable surfaces. |
| `low_ndwi ≤ 0.35` | Relatively water-like response; combined with predicted water class before flagging conservation review. |
| Distance ≤ 300 m | Pixel-centre distance on the 30 m EPSG:32644 grid. Vegetation proximity screens corridors; high/repeated hotspot proximity screens existing predicted water for conservation review. |

### Intervention rules and location precision

- **Tree plantation:** built-up, low-NDVI cells meeting the high/very-high and ≥2/4 hotspot rule. The footprint is only a remotely sensed surface screen; it does not prove plantable land, utilities clearance, access or ownership.
- **Green corridors:** tree-screen cells within 300 m of Phase 5 predicted vegetation. It does not identify a continuous right-of-way or street alignment.
- **Permeable surfaces:** built-up cells meeting the heat rule with normalized NDBI and low-NDWI risk scores each ≥0.65. Field/site engineering is required.
- **Waterbody conservation:** predicted water-class cells with `low_ndwi ≤ 0.35` within 300 m of qualifying heat-focus cells. These are not verified waterbody boundaries.
- **Urban parks:** a ward-level feasibility recommendation where built-up, low-NDVI, qualifying heat-focus evidence exists. No park parcel or park area is selected.
- **Green roofs and cool roofs:** ward-level strategy flags where qualifying built-up, low-NDVI, high-NDBI heat-focus evidence exists. Building footprints, roof materials, roof condition, structural capacity and ownership are not available; no individual roof is selected.

Bare-land and agricultural labels do **not** trigger recommendations. Their Phase 5 spatial-holdout precision was only 0.0659 and 0.2134, respectively. Built-up, vegetation and water are also predicted classes, not contemporary field verification.

### Priority levels

Priority is a screening rank within evidence footprints, not a benefit or cost estimate. **P1** requires at least half of supporting pixels to be Very High and at least half to have hotspot frequency ≥3/4. **P2** requires either of those shares to be at least half. Other qualifying evidence is **P3**. The rule is deterministic and is not calibrated against intervention outcomes.

## Area accounting and results

Areas are planar pixel areas from the 30 m EPSG:32644 grid (0.000900 km² per cell). A **screened area** is the area of pixels meeting a rule, not the area that could actually be treated. It may overlap between interventions and must not be summed as a unique intervention footprint. `estimated_intervention_area_km2` is null throughout because parcel availability and treatable area are not supported by the available data.

| Screening priority | Pixels | Area (km²) | % of valid assessed area |
|---|---:|---:|---:|
| P1 — highest screening priority | 11381 | 10.243 | 1.79% |
| P2 — elevated screening priority | 5596 | 5.036 | 0.88% |
| P3 — further assessment | 20712 | 18.641 | 3.27% |

| Intervention | Screened evidence area (km²) | GeoJSON features | Wards with evidence |
|---|---:|---:|---:|
| Tree plantation | 32.982 | 129 | 128 |
| Green corridors | 32.338 | 129 | 128 |
| Permeable surfaces | 0.019 | 16 | 15 |
| Waterbody conservation | 0.919 | 40 | 39 |
| Urban parks | 32.982 | 128 | 128 |
| Green roofs | 31.590 | 127 | 127 |
| Cool roofs | 31.590 | 127 | 127 |

High/Very High susceptibility covers 187.41 km² (32.84% of the valid assessed area). Qualifying ≥2/4 heat-focus cells cover 80.12 km². Predicted built-up area is 277.38 km²; predicted vegetation area is 125.97 km²; low-NDVI screen area is 334.29 km². These are raster classification/indicator summaries and inherit their source limitations.

Ward-level metrics are in `data/processed/cooling_recommendations/ward_recommendations.csv`. The CSV includes all 145 available ward polygons, including wards with no rule-triggered evidence; area fields refer to assessed 30 m pixel centres. The 59.61 km² GHMC portion without an available ward polygon is not assigned to a ward.

## Map and machine-readable outputs

- `data/processed/cooling_recommendations/cooling_recommendations.geojson`: evidence footprints and ward-level strategy extents. Raster footprints are clipped to GHMC; ward strategy geometries are whole clipped wards and are explicitly marked as non-site-specific.
- `data/processed/cooling_recommendations/ward_recommendations.csv`: ward summaries and rule-triggered interventions.
- `data/processed/cooling_recommendations/cooling_dashboard.json`: compact summary, intervention counts/areas, ward rows and caveats for a future interface.
- `data/processed/cooling_recommendations/intervention_priority.tif`: P1/P2/P3 screening codes 1/2/3, 0 for assessed non-candidate cells, and NoData 255 outside or unassessed; EPSG:32644, native 30 m grid.
- `data/processed/visualizations/intervention_priority_map.png`: GHMC-wide priority map of raster-derived tree, corridor, permeable-surface and waterbody screening footprints, with ward outlines, legend, units and scale. Ward-level park/roof strategies are represented in GeoJSON/CSV, not as pixel-level sites on this map.

## Limitations and required follow-up

- Phase 5 bare-land and agricultural precision is weak; those labels are excluded from intervention triggers. Built-up and vegetation labels still have model error and are not field-verified.
- Phase 7 is an exploratory weighted overlay, not ground-truth validated. Its susceptibility classes are index bins, not calibrated health or engineering thresholds.
- Four Landsat dates over 24 days are short-term observations; neither hotspot recurrence nor recommendation priority is a long-term heat-risk estimate.
- Sentinel indices and land cover are from one 2025-05-07 acquisition. Conditions may differ at implementation time.
- No parcel boundaries, land ownership, vacancy, public access, building footprints, roof condition, street-tree inventory, utility constraints, or engineering survey were provided. No available land, roof, or intervention area is asserted.
- An existing OpenMapTiles MBTiles extract has a 2020-02-10 source timestamp and generic park/building/transportation/water layers. It was not used to confirm current site availability or intervention footprints.
- Ward boundaries are incomplete and carry 2017–2018-era source timestamps. Uncovered GHMC pixels are not assigned to wards.
- Correlation or co-location among remote-sensing indicators is not evidence of causation. No temperature reduction, health benefit, cost, feasibility or implementation success is predicted.

Before any intervention, verify candidate conditions with current high-resolution imagery, cadastral/ownership and asset data, field inspection, utility/engineering constraints, community consultation, and an independent evaluation design. The map is a prioritization aid for that investigation only.

## Validation status

The workflow checks source CRS, resolution, band schema, grid alignment, score/category consistency, NoData masks, candidate-rule constraints, feature geometry validity and GHMC clipping, ward row counts, area arithmetic, priority raster codes, and PNG integrity. These are processing/output checks, not scientific ground-truth validation.
