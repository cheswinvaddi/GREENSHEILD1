# Phase 9 — Urban cooling intervention simulation

## Purpose and scientific interpretation

Phase 9 compares hypothetical intervention-coverage scenarios against the existing Phase 5 predicted land-cover map. Scenarios report **eligible area, selected coverage, and categorical land-cover composition only**. They do not predict or estimate land-surface temperature (LST), air temperature, cooling magnitude, health effects, costs, or intervention success. No cooling temperature-reduction value is fabricated.

The Phase 7 susceptibility index is exploratory and not ground-truth validated; it is not a human heat-risk model. Landsat LST is surface temperature, not atmospheric air temperature. The Phase 6 hotspot-frequency context comes from four scenes between 2025-04-14 and 2025-05-08 (24 days), not a long-term climatology. Sentinel-2 indices and Phase 5 land cover are from 2025-05-07.

## Data, grid, and masks

- Baseline land cover: Phase 5 2025-05-07 classification, originally 20 m EPSG:32644; nearest-neighbour aligned by the Phase 8 input validator to the common 30 m Landsat grid.
- Heat evidence: Phase 7 susceptibility classes/scores and Phase 6 hotspot frequency, aligned to the native 30 m EPSG:32644 grid.
- NDVI, NDBI and NDWI context: normalized Phase 7 component stack (Sentinel-2, 2025-05-07).
- Assessed extent: 634,167 valid pixels (570.750 km²; 93.64% of GHMC pixel centres). NoData and pixels outside GHMC remain NoData.
- Pixel area: 0.000900 km². Raster classes are categorical; no continuous or temperature raster is resampled by this phase.

Scenario eligibility is derived from the Phase 8 screening rules: predicted built-up cover, High/Very High susceptibility (classes 4/5), and hotspot frequency ≥2 of 4 dates. Intervention-specific masks further require low-NDVI, high-NDBI, or vegetation proximity as documented below. Bare-land and agricultural classes do not trigger scenario eligibility because their Phase 5 spatial-holdout precision was weak (0.0659 and 0.2134). Predicted built-up and vegetation labels remain uncertain.

## Scenario definitions and assumptions

| Scenario | Eligible evidence | Proposed map behavior | Interpretation |
|---|---|---|---|
| Increase vegetation coverage | Phase 8 tree-plantation screening mask: built-up, low-NDVI risk score ≥0.65, High/Very High susceptibility and hotspot frequency ≥2/4. | Selected 30 m pixels are reclassified as Vegetation. | Potential greening coverage only; full-pixel conversion is a simplifying scenario, not a verified site or fractional canopy estimate. |
| Convert built-up to green space | Built-up pixels with High/Very High susceptibility and hotspot frequency ≥2/4. | Selected pixels are reclassified as Vegetation. | Hypothetical conversion; parcel availability, ownership, access and engineering constraints are unknown. |
| Green roofs | Phase 8 roof-screen mask, additionally requiring normalized NDBI ≥0.65. | Selected coverage is marked in the scenario band; land-cover class stays Built-up. | Roof footprint, construction, structural capacity and roof area are unavailable; selected 30 m cells are not actual roof polygons. |
| Tree coverage | Phase 8 tree-plantation screening mask. | Selected coverage is marked; land-cover class stays Built-up. | Canopy is treated as an overlay because 30 m classification cannot measure sub-pixel tree fraction. |
| Urban green corridors | Phase 8 green-corridor mask: tree-screening cells within 300 m of predicted vegetation. | Selected pixels are reclassified as Vegetation. | Connectivity screening only; street alignment and right-of-way are not established. |

Percentages 5%, 10%, 20% mean the requested share of each intervention's **eligible pixels**, not the share of GHMC and not an implementation target. The workflow rounds the selected pixel count up to the nearest whole pixel; actual coverage can therefore slightly exceed the requested percentage. A stable ranking selects higher Phase 7 susceptibility score and hotspot frequency first, then the intervention-specific normalized indicator (or closer vegetation for corridors), with raster row/column as deterministic tie-breaker. This ranking allocates hypothetical coverage, not feasible sites.

For land-cover-conversion scenarios, selected predicted built-up cells are recoded to class 2 (Vegetation). Green-roof and tree-canopy scenarios retain the coarse class and record treatment coverage separately. No partial-pixel land-cover fraction is inferred. Changes in class area are scenario bookkeeping only, not verified future land cover.

## Scenario comparison

| Intervention | Requested eligible share | Eligible area (km²) | Selected coverage (km²) | Actual eligible share | Vegetation class area change (km²) |
|---|---:|---:|---:|---:|---:|
| Increase vegetation coverage | 5.00% | 32.9823 | 1.6497 | 5.00% | +1.6497 |
| Increase vegetation coverage | 10.00% | 32.9823 | 3.2985 | 10.00% | +3.2985 |
| Increase vegetation coverage | 20.00% | 32.9823 | 6.5970 | 20.00% | +6.5970 |
| Convert built-up areas to green spaces | 5.00% | 37.2906 | 1.8648 | 5.00% | +1.8648 |
| Convert built-up areas to green spaces | 10.00% | 37.2906 | 3.7296 | 10.00% | +3.7296 |
| Convert built-up areas to green spaces | 20.00% | 37.2906 | 7.4583 | 20.00% | +7.4583 |
| Introduce green roofs | 5.00% | 31.5900 | 1.5795 | 5.00% | +0.0000 |
| Introduce green roofs | 10.00% | 31.5900 | 3.1590 | 10.00% | +0.0000 |
| Introduce green roofs | 20.00% | 31.5900 | 6.3180 | 20.00% | +0.0000 |
| Increase tree coverage | 5.00% | 32.9823 | 1.6497 | 5.00% | +0.0000 |
| Increase tree coverage | 10.00% | 32.9823 | 3.2985 | 10.00% | +0.0000 |
| Increase tree coverage | 20.00% | 32.9823 | 6.5970 | 20.00% | +0.0000 |
| Create urban green corridors | 5.00% | 32.3379 | 1.6173 | 5.00% | +1.6173 |
| Create urban green corridors | 10.00% | 32.3379 | 3.2346 | 10.00% | +3.2346 |
| Create urban green corridors | 20.00% | 32.3379 | 6.4683 | 20.00% | +6.4683 |

`land_cover_composition.csv` reports baseline/proposed pixel counts, areas, shares and percentage-point changes for all five classes in every scenario. `scenario_comparison.csv` reports eligible and selected coverage and conversion totals. Screened coverage is a grid-cell footprint, **not confirmed available, treatable, or roof area**. Scenario areas can overlap across different interventions; do not sum them as a unique program footprint.

## Maps and GeoTIFFs

Each scenario has a four-band GeoTIFF and a two-panel before/after map. The raster bands are baseline class, proposed class, eligibility mask and selected-coverage mask. Codes use the existing land-cover classes 1–5 and binary mask values 0/1; NoData is 255 in every band. The proposed map overlays selected coverage so roof/tree scenarios remain visually distinct even though the categorical land-cover class is unchanged. The maps compare current predicted cover with hypothetical coverage; they are not observed future conditions and do not show temperature changes.

## Cooling-potential interpretation

Vegetation, tree canopy, green roofs and connected green spaces have qualitative potential to contribute shade or evapotranspirative cooling under suitable local conditions. This project has no calibrated physical energy-balance model, empirical intervention response function, paired post-intervention observations, or field measurements. Accordingly, no numerical temperature reduction is available. These scenarios are coverage comparisons, not cooling simulations in a physical-temperature sense.

## Limitations

- Phase 5 is a Random Forest classification trained against ESA WorldCover 2021, four years before the 2025 imagery. Its bare-land and agricultural precision is especially weak; those classes are excluded from eligibility but other classes still have error.
- Phase 7 is an expert-weighted screening index, not independent ground truth. Its categories are not calibrated intervention thresholds.
- The four Landsat observations span only 24 days and cannot establish long-term heat patterns or trends.
- A 30 m cell can contain roofs, roads, trees, and other surfaces. Full-cell land-cover conversion is a simplifying accounting assumption; it does not resolve partial coverage.
- No current parcel availability, land ownership, building footprints, roof condition, structural capacity, access, utilities, costs, or implementation constraints are modeled.
- Percentages are scenario inputs and not targets, optimized allocations, or evidence of feasible projects. Priority ranking is deterministic but not a validated benefit ranking.
- No actual or hypothetical LST/air-temperature change is calculated or reported.

## Files and validation

- `data/processed/cooling_simulation/scenarios/`: one four-band GeoTIFF per intervention/percentage.
- `data/processed/cooling_simulation/maps/`: before/after comparison map per intervention/percentage.
- `data/processed/cooling_simulation/scenario_comparison.csv`: coverage and overall class-area change by scenario.
- `data/processed/cooling_simulation/land_cover_composition.csv`: detailed baseline/proposed composition per class and scenario.
- `data/processed/cooling_simulation/scenario_summary.json`: machine-readable scenario settings, results, and caveats.
- Automated checks verify scenario percentages, deterministic selection, valid/eligible masks, land-cover transitions, EPSG:32644/30 m alignment, NoData preservation, class-area arithmetic, CSV totals, map integrity, and absence of temperature-change claims. These checks do not validate intervention effectiveness.
