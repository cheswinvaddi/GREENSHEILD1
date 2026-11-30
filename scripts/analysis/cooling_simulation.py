"""Generate hypothetical urban cooling intervention coverage scenarios."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

import matplotlib

matplotlib.use("Agg")

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.patches import Patch
from mpl_toolkits.axes_grid1.anchored_artists import AnchoredSizeBar

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.analysis.cooling_recommendations import (  # noqa: E402
    COMPONENT_INDEX,
    HIGH_CLASSES,
    LOW_VEGETATION_RISK_THRESHOLD,
    MIN_HOTSPOT_FREQUENCY,
    PROXIMITY_METERS,
    _load_inputs as load_phase8_inputs,
    build_candidate_masks,
    distance_to_sources,
    priority_codes,
)
from scripts.analysis.urban_heat_common import (  # noqa: E402
    CLASS_NODATA,
    EXPECTED_CRS,
    LAND_COVER_NAMES,
    write_csv,
    write_json,
    write_raster,
    write_text,
)

OUTPUT_DIR = ROOT / "data/processed/cooling_simulation"
RASTER_DIR = OUTPUT_DIR / "scenarios"
MAP_DIR = OUTPUT_DIR / "maps"
REPORT_PATH = ROOT / "docs/COOLING_SIMULATION.md"
COMPARISON_CSV = OUTPUT_DIR / "scenario_comparison.csv"
COMPOSITION_CSV = OUTPUT_DIR / "land_cover_composition.csv"
SUMMARY_JSON = OUTPUT_DIR / "scenario_summary.json"

DEFAULT_PERCENTAGES = (5.0, 10.0, 20.0)
SCENARIO_DEFINITIONS: dict[str, dict[str, Any]] = {
    "vegetation_increase": {
        "label": "Increase vegetation coverage",
        "eligible_mask": "tree_plantation",
        "cover_transition": True,
        "ranking_component": "low_ndvi",
        "qualitative_potential": "Potential for increased vegetative cover, shade and evapotranspiration.",
        "explanation": (
            "Reclassifies selected built-up, low-NDVI, high/very-high susceptibility "
            "screening pixels with hotspots on at least 2 of 4 dates as vegetation."
        ),
    },
    "builtup_to_green_space": {
        "label": "Convert built-up areas to green spaces",
        "eligible_mask": "built_up_heat_focus",
        "cover_transition": True,
        "ranking_component": "low_ndvi",
        "qualitative_potential": "Potential for green-space conversion, subject to verified land availability.",
        "explanation": (
            "Reclassifies selected predicted built-up pixels with high/very-high "
            "susceptibility and hotspots on at least 2 of 4 dates as vegetation."
        ),
    },
    "green_roofs": {
        "label": "Introduce green roofs",
        "eligible_mask": "green_roofs",
        "cover_transition": False,
        "ranking_component": "ndbi",
        "qualitative_potential": "Potential roof-level greening; roof feasibility and benefit are not modeled.",
        "explanation": (
            "Marks selected built-up roof-screening pixels as hypothetical green-roof "
            "coverage. The coarse land-cover class remains built-up."
        ),
    },
    "tree_coverage": {
        "label": "Increase tree coverage",
        "eligible_mask": "tree_plantation",
        "cover_transition": False,
        "ranking_component": "low_ndvi",
        "qualitative_potential": "Potential tree-canopy coverage, subject to site and utility checks.",
        "explanation": (
            "Marks selected low-NDVI built-up heat-screening pixels as hypothetical "
            "tree coverage. The 30 m land-cover class remains built-up because canopy "
            "fraction is not resolved by the source classification."
        ),
    },
    "green_corridors": {
        "label": "Create urban green corridors",
        "eligible_mask": "green_corridor",
        "cover_transition": True,
        "ranking_component": "vegetation_proximity",
        "qualitative_potential": "Potential for improved green-space connectivity; rights-of-way are not verified.",
        "explanation": (
            "Reclassifies selected built-up tree-screening pixels within 300 m of "
            "predicted vegetation as vegetation. This does not identify a continuous "
            "street or right-of-way."
        ),
    },
}

LAND_COVER_COLORS = {
    1: "#d27d65",
    2: "#3b9b68",
    3: "#4b9bd3",
    4: "#d9c27a",
    5: "#92b75c",
}
SCENARIO_COVERAGE_COLOR = "#d000a8"
SCENARIO_BAND_NAMES = (
    "baseline_land_cover_class",
    "proposed_land_cover_class",
    "eligible_intervention_area",
    "selected_intervention_coverage",
)


def validate_percentages(percentages: Sequence[float]) -> tuple[float, ...]:
    """Validate requested shares of eligible pixels and preserve caller order."""
    if not percentages:
        raise ValueError("Provide at least one intervention percentage.")
    normalized = tuple(float(value) for value in percentages)
    if any(not np.isfinite(value) or value < 0.0 or value > 100.0 for value in normalized):
        raise ValueError("Intervention percentages must be finite values from 0 to 100.")
    if len(set(normalized)) != len(normalized):
        raise ValueError("Intervention percentages must be unique.")
    return normalized


def select_pixels(
    eligible: np.ndarray,
    percentage: float,
    susceptibility_score: np.ndarray,
    hotspot_frequency: np.ndarray,
    priority_code: np.ndarray,
    tie_breaker: np.ndarray,
) -> np.ndarray:
    """Select a deterministic top-ranked share of eligible pixels."""
    arrays = (susceptibility_score, hotspot_frequency, priority_code, tie_breaker)
    if eligible.ndim != 2 or any(array.shape != eligible.shape for array in arrays):
        raise ValueError("Selection inputs must have matching 2D shapes.")
    if not np.isfinite(percentage) or not 0.0 <= percentage <= 100.0:
        raise ValueError("Intervention percentage must be finite and in [0, 100].")
    if not np.all(np.isfinite(susceptibility_score[eligible])) or not np.all(
        np.isfinite(tie_breaker[eligible])
    ):
        raise ValueError("Ranking inputs must be finite on eligible pixels.")
    selected = np.zeros(eligible.shape, dtype=bool)
    indices = np.flatnonzero(eligible)
    if indices.size == 0 or percentage == 0.0:
        return selected
    selected_count = min(indices.size, math.ceil(indices.size * percentage / 100.0))
    flat_score = susceptibility_score.ravel()
    flat_frequency = hotspot_frequency.ravel()
    flat_priority = priority_code.ravel()
    flat_tie_breaker = tie_breaker.ravel()
    order = np.lexsort(
        (
            indices,
            -flat_tie_breaker[indices],
            -flat_frequency[indices],
            -flat_score[indices],
            flat_priority[indices],
        )
    )
    selected.ravel()[indices[order[:selected_count]]] = True
    return selected


def scenario_raster_bands(
    baseline_land_cover: np.ndarray,
    valid: np.ndarray,
    eligible: np.ndarray,
    selected: np.ndarray,
    *,
    convert_to_vegetation: bool,
) -> tuple[np.ndarray, np.ndarray]:
    """Build the four-band scenario raster and proposed categorical surface."""
    shapes = {
        baseline_land_cover.shape,
        valid.shape,
        eligible.shape,
        selected.shape,
    }
    if len(shapes) != 1 or baseline_land_cover.ndim != 2:
        raise ValueError("Scenario arrays must be matching 2D grids.")
    if np.any((eligible | selected) & ~valid) or np.any(selected & ~eligible):
        raise ValueError("Intervention masks must be valid and selected pixels eligible.")
    if np.any(valid & ~np.isin(baseline_land_cover, tuple(LAND_COVER_NAMES))):
        raise ValueError("Valid baseline land-cover pixels must use known classes 1–5.")
    if convert_to_vegetation and np.any(selected & (baseline_land_cover != 1)):
        raise ValueError("Land-cover conversion is limited to predicted built-up pixels.")

    baseline = np.full(valid.shape, CLASS_NODATA, dtype=np.uint8)
    proposed = np.full(valid.shape, CLASS_NODATA, dtype=np.uint8)
    eligible_band = np.full(valid.shape, CLASS_NODATA, dtype=np.uint8)
    selected_band = np.full(valid.shape, CLASS_NODATA, dtype=np.uint8)
    baseline[valid] = baseline_land_cover[valid]
    proposed[valid] = baseline_land_cover[valid]
    eligible_band[valid] = eligible[valid].astype(np.uint8)
    selected_band[valid] = selected[valid].astype(np.uint8)
    if convert_to_vegetation:
        proposed[selected] = 2
    bands = np.stack((baseline, proposed, eligible_band, selected_band))
    return bands, proposed


def land_cover_composition(
    baseline: np.ndarray,
    proposed: np.ndarray,
    valid: np.ndarray,
    pixel_area_km2: float,
) -> list[dict[str, Any]]:
    """Summarize class counts/areas for baseline and proposed categorical grids."""
    if baseline.shape != proposed.shape or baseline.shape != valid.shape:
        raise ValueError("Land-cover composition inputs must have matching shapes.")
    total = int(np.count_nonzero(valid))
    if total == 0 or pixel_area_km2 <= 0.0:
        raise ValueError("Composition requires valid pixels and positive pixel area.")
    rows = []
    for class_code, class_name in LAND_COVER_NAMES.items():
        baseline_count = int(np.count_nonzero(valid & (baseline == class_code)))
        proposed_count = int(np.count_nonzero(valid & (proposed == class_code)))
        baseline_area = round(baseline_count * pixel_area_km2, 6)
        proposed_area = round(proposed_count * pixel_area_km2, 6)
        rows.append(
            {
                "class_code": class_code,
                "land_cover_class": class_name,
                "baseline_pixel_count": baseline_count,
                "baseline_area_km2": baseline_area,
                "baseline_percent_of_valid_area": 100.0 * baseline_count / total,
                "proposed_pixel_count": proposed_count,
                "proposed_area_km2": proposed_area,
                "proposed_percent_of_valid_area": 100.0 * proposed_count / total,
                "area_change_km2": round(proposed_area - baseline_area, 6),
                "percentage_point_change": (
                    100.0 * (proposed_count - baseline_count) / total
                ),
            }
        )
    if sum(row["baseline_pixel_count"] for row in rows) != total:
        raise ValueError("Baseline class counts do not sum to valid raster coverage.")
    if sum(row["proposed_pixel_count"] for row in rows) != total:
        raise ValueError("Proposed class counts do not sum to valid raster coverage.")
    return rows


def _scenario_id(intervention: str, percentage: float) -> str:
    percent_slug = f"{percentage:g}".replace(".", "p")
    return f"{intervention}_p{percent_slug}"


def _prepare_candidate_masks(inputs: dict[str, Any]) -> tuple[dict[str, np.ndarray], np.ndarray]:
    valid = inputs["valid"]
    land_cover = inputs["land_cover"]
    vegetation = valid & (land_cover == 2)
    heat_focus = valid & np.isin(inputs["classes"], HIGH_CLASSES) & (
        inputs["frequency"] >= MIN_HOTSPOT_FREQUENCY
    )
    pixel_y = abs(inputs["transform"].e)
    pixel_x = abs(inputs["transform"].a)
    vegetation_distance, _ = distance_to_sources(vegetation, pixel_y, pixel_x)
    heat_distance, _ = distance_to_sources(heat_focus, pixel_y, pixel_x)
    masks, _ = build_candidate_masks(
        inputs["classes"],
        inputs["frequency"],
        inputs["components"],
        land_cover,
        valid,
        vegetation_distance <= PROXIMITY_METERS,
        heat_distance <= PROXIMITY_METERS,
    )
    masks["built_up_heat_focus"] = masks["built_up"] & masks["persistent_heat_focus"]
    masks["valid"] = valid
    return masks, vegetation_distance


def _scenario_priority(inputs: dict[str, Any]) -> np.ndarray:
    return priority_codes(inputs["classes"], inputs["frequency"])


def _save_scenario_map(
    baseline: np.ndarray,
    proposed: np.ndarray,
    selected: np.ndarray,
    valid: np.ndarray,
    inputs: dict[str, Any],
    *,
    intervention: str,
    percentage: float,
    path: Path,
    overwrite: bool,
) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing to write through symlink: {path}")
    if path.exists() and not overwrite:
        raise FileExistsError(f"Scenario map already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    cmap = ListedColormap([LAND_COVER_COLORS[index] for index in range(1, 6)])
    norm = BoundaryNorm(np.arange(0.5, 6.5, 1.0), cmap.N)
    extent = (
        inputs["transform"].c,
        inputs["transform"].c + inputs["shape"][1] * inputs["transform"].a,
        inputs["transform"].f + inputs["shape"][0] * inputs["transform"].e,
        inputs["transform"].f,
    )
    figure, axes = plt.subplots(1, 2, figsize=(15, 8), constrained_layout=True)
    for axis, values, title in (
        (axes[0], baseline, "Before — predicted land cover"),
        (axes[1], proposed, "After — hypothetical scenario"),
    ):
        displayed = np.ma.masked_where(~valid, values)
        axis.imshow(
            displayed,
            extent=extent,
            cmap=cmap,
            norm=norm,
            interpolation="nearest",
        )
        if axis is axes[1] and selected.any():
            selected_overlay = np.ma.masked_where(~selected, selected.astype(np.uint8))
            axis.imshow(
                selected_overlay,
                extent=extent,
                cmap=ListedColormap([SCENARIO_COVERAGE_COLOR]),
                vmin=0,
                vmax=1,
                interpolation="nearest",
                alpha=0.95,
            )
        inputs["wards"].boundary.plot(
            ax=axis,
            color="#4d6575",
            linewidth=0.22,
            alpha=0.45,
            zorder=2,
        )
        gpd.GeoSeries([inputs["ghmc"]], crs=inputs["crs"]).boundary.plot(
            ax=axis,
            color="#17324d",
            linewidth=1.0,
            zorder=3,
        )
        axis.set_title(title, fontsize=11, fontweight="bold")
        axis.set_xlabel("UTM Zone 44N easting (m)")
        axis.set_ylabel("UTM Zone 44N northing (m)")
        axis.set_aspect("equal")
        axis.grid(color="#b0bec5", linewidth=0.2, alpha=0.35)
        axis.add_artist(
            AnchoredSizeBar(
                axis.transData,
                5_000,
                "5 km",
                "lower right",
                pad=0.3,
                color="#17324d",
                frameon=True,
                size_vertical=80,
            )
        )
    land_cover_legend = [
        Patch(
            facecolor=LAND_COVER_COLORS[class_code],
            edgecolor="#324",
            label=LAND_COVER_NAMES[class_code],
        )
        for class_code in LAND_COVER_NAMES
    ]
    land_cover_legend.append(
        Patch(
            facecolor=SCENARIO_COVERAGE_COLOR,
            edgecolor="#324",
            label="Selected hypothetical coverage",
        )
    )
    figure.legend(
        handles=land_cover_legend,
        loc="lower center",
        ncol=6,
        frameon=False,
        bbox_to_anchor=(0.5, -0.035),
    )
    scenario_label = SCENARIO_DEFINITIONS[intervention]["label"]
    figure.suptitle(
        f"GREEN SHIELD — {scenario_label} ({percentage:g}% of eligible area)\n"
        "Coverage scenario only; no temperature change is modeled",
        fontsize=14,
        fontweight="bold",
        color="#17324d",
    )
    figure.text(
        0.5,
        0.005,
        "EPSG:32644 · native 30 m grid · full-pixel class conversion is a simplifying "
        "assumption · treatment coverage does not confirm land availability",
        ha="center",
        fontsize=8,
        color="#455a64",
    )
    temporary_path = path.with_name(f".{path.stem}.tmp.png")
    try:
        figure.savefig(temporary_path, dpi=150, format="png")
        temporary_path.replace(path)
    finally:
        plt.close(figure)
        temporary_path.unlink(missing_ok=True)


def _composition_rows(
    scenario_id: str,
    intervention: str,
    percentage: float,
    rows: list[dict[str, Any]],
) -> list[list[object]]:
    return [
        [
            scenario_id,
            intervention,
            percentage,
            row["class_code"],
            row["land_cover_class"],
            row["baseline_pixel_count"],
            f'{row["baseline_area_km2"]:.6f}',
            f'{row["baseline_percent_of_valid_area"]:.6f}',
            row["proposed_pixel_count"],
            f'{row["proposed_area_km2"]:.6f}',
            f'{row["proposed_percent_of_valid_area"]:.6f}',
            f'{row["area_change_km2"]:.6f}',
            f'{row["percentage_point_change"]:.6f}',
        ]
        for row in rows
    ]


def _report_text(summary: dict[str, Any]) -> str:
    scenario_rows = "\n".join(
        f'| {row["intervention"]} | {row["requested_percent_of_eligible"]:.2f}% | '
        f'{row["eligible_area_km2"]:.4f} | {row["selected_area_km2"]:.4f} | '
        f'{row["actual_coverage_percent_of_eligible"]:.2f}% | '
        f'{row["vegetation_area_change_km2"]:+.4f} |'
        for row in summary["scenarios"]
    )
    return f"""# Phase 9 — Urban cooling intervention simulation

## Purpose and scientific interpretation

Phase 9 compares hypothetical intervention-coverage scenarios against the existing Phase 5 predicted land-cover map. Scenarios report **eligible area, selected coverage, and categorical land-cover composition only**. They do not predict or estimate land-surface temperature (LST), air temperature, cooling magnitude, health effects, costs, or intervention success. No cooling temperature-reduction value is fabricated.

The Phase 7 susceptibility index is exploratory and not ground-truth validated; it is not a human heat-risk model. Landsat LST is surface temperature, not atmospheric air temperature. The Phase 6 hotspot-frequency context comes from four scenes between 2025-04-14 and 2025-05-08 (24 days), not a long-term climatology. Sentinel-2 indices and Phase 5 land cover are from 2025-05-07.

## Data, grid, and masks

- Baseline land cover: Phase 5 2025-05-07 classification, originally 20 m EPSG:32644; nearest-neighbour aligned by the Phase 8 input validator to the common 30 m Landsat grid.
- Heat evidence: Phase 7 susceptibility classes/scores and Phase 6 hotspot frequency, aligned to the native 30 m EPSG:32644 grid.
- NDVI, NDBI and NDWI context: normalized Phase 7 component stack (Sentinel-2, 2025-05-07).
- Assessed extent: {summary["valid_pixels"]:,} valid pixels ({summary["valid_area_km2"]:.3f} km²; {summary["valid_percent_of_ghmc_pixel_centers"]:.2f}% of GHMC pixel centres). NoData and pixels outside GHMC remain NoData.
- Pixel area: {summary["grid"]["pixel_area_km2"]:.6f} km². Raster classes are categorical; no continuous or temperature raster is resampled by this phase.

Scenario eligibility is derived from the Phase 8 screening rules: predicted built-up cover, High/Very High susceptibility (classes 4/5), and hotspot frequency ≥{MIN_HOTSPOT_FREQUENCY} of 4 dates. Intervention-specific masks further require low-NDVI, high-NDBI, or vegetation proximity as documented below. Bare-land and agricultural classes do not trigger scenario eligibility because their Phase 5 spatial-holdout precision was weak (0.0659 and 0.2134). Predicted built-up and vegetation labels remain uncertain.

## Scenario definitions and assumptions

| Scenario | Eligible evidence | Proposed map behavior | Interpretation |
|---|---|---|---|
| Increase vegetation coverage | Phase 8 tree-plantation screening mask: built-up, low-NDVI risk score ≥{LOW_VEGETATION_RISK_THRESHOLD:.2f}, High/Very High susceptibility and hotspot frequency ≥2/4. | Selected 30 m pixels are reclassified as Vegetation. | Potential greening coverage only; full-pixel conversion is a simplifying scenario, not a verified site or fractional canopy estimate. |
| Convert built-up to green space | Built-up pixels with High/Very High susceptibility and hotspot frequency ≥2/4. | Selected pixels are reclassified as Vegetation. | Hypothetical conversion; parcel availability, ownership, access and engineering constraints are unknown. |
| Green roofs | Phase 8 roof-screen mask, additionally requiring normalized NDBI ≥0.65. | Selected coverage is marked in the scenario band; land-cover class stays Built-up. | Roof footprint, construction, structural capacity and roof area are unavailable; selected 30 m cells are not actual roof polygons. |
| Tree coverage | Phase 8 tree-plantation screening mask. | Selected coverage is marked; land-cover class stays Built-up. | Canopy is treated as an overlay because 30 m classification cannot measure sub-pixel tree fraction. |
| Urban green corridors | Phase 8 green-corridor mask: tree-screening cells within {PROXIMITY_METERS:.0f} m of predicted vegetation. | Selected pixels are reclassified as Vegetation. | Connectivity screening only; street alignment and right-of-way are not established. |

Percentages {", ".join(f"{value:g}%" for value in summary["percentages"])} mean the requested share of each intervention's **eligible pixels**, not the share of GHMC and not an implementation target. The workflow rounds the selected pixel count up to the nearest whole pixel; actual coverage can therefore slightly exceed the requested percentage. A stable ranking selects higher Phase 7 susceptibility score and hotspot frequency first, then the intervention-specific normalized indicator (or closer vegetation for corridors), with raster row/column as deterministic tie-breaker. This ranking allocates hypothetical coverage, not feasible sites.

For land-cover-conversion scenarios, selected predicted built-up cells are recoded to class 2 (Vegetation). Green-roof and tree-canopy scenarios retain the coarse class and record treatment coverage separately. No partial-pixel land-cover fraction is inferred. Changes in class area are scenario bookkeeping only, not verified future land cover.

## Scenario comparison

| Intervention | Requested eligible share | Eligible area (km²) | Selected coverage (km²) | Actual eligible share | Vegetation class area change (km²) |
|---|---:|---:|---:|---:|---:|
{scenario_rows}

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
"""


def validate_outputs(
    inputs: dict[str, Any],
    scenarios: list[dict[str, Any]],
    comparison_rows: list[dict[str, Any]],
    composition_rows: list[dict[str, Any]],
) -> dict[str, int | float]:
    valid = inputs["valid"]
    expected_grid = (
        inputs["crs"],
        inputs["transform"],
        inputs["shape"],
        (abs(inputs["transform"].a), abs(inputs["transform"].e)),
    )
    for scenario in scenarios:
        with rasterio.open(scenario["raster_path"]) as dataset:
            actual_grid = (dataset.crs, dataset.transform, dataset.shape, dataset.res)
            if (
                actual_grid != expected_grid
                or dataset.count != len(SCENARIO_BAND_NAMES)
                or dataset.nodata != CLASS_NODATA
                or dataset.descriptions != SCENARIO_BAND_NAMES
            ):
                raise ValueError(f"Unexpected scenario raster metadata: {scenario['raster_path']}")
            bands = dataset.read()
            tags = dataset.tags()
        if tags.get("temperature_change_modeled") != "false":
            raise ValueError("Scenario raster must explicitly state that temperature is not modeled.")
        if tags.get("temperature_change_observed") != "false":
            raise ValueError("Scenario raster must not claim observed temperature change.")
        expected_bands, expected_proposed = scenario_raster_bands(
            inputs["land_cover"],
            valid,
            scenario["eligible"],
            scenario["selected"],
            convert_to_vegetation=scenario["convert_to_vegetation"],
        )
        if not np.array_equal(bands, expected_bands):
            raise ValueError(f"Scenario raster values do not reproduce: {scenario['raster_path']}")
        if not np.array_equal(expected_proposed, scenario["proposed"]):
            raise ValueError("Scenario proposed land cover differs from its stored bands.")
        if np.any(scenario["selected"] & ~scenario["eligible"]):
            raise ValueError("Scenario coverage extends outside its eligible mask.")
        if np.any(scenario["selected"] & ~valid):
            raise ValueError("Scenario coverage includes an invalid/NoData pixel.")
        if scenario["convert_to_vegetation"] and np.any(
            scenario["selected"] & (inputs["land_cover"] != 1)
        ):
            raise ValueError("A scenario reclassified a non-built-up pixel.")

        composition = land_cover_composition(
            inputs["land_cover"],
            scenario["proposed"],
            valid,
            inputs["pixel_area_km2"],
        )
        if not np.isclose(
            sum(row["area_change_km2"] for row in composition),
            0.0,
            atol=1e-8,
        ):
            raise ValueError("Scenario class-area changes do not sum to zero.")
        from PIL import Image

        with Image.open(scenario["map_path"]) as image:
            if image.format != "PNG" or image.width < 1000 or image.height < 500:
                raise ValueError(f"Invalid scenario comparison map: {scenario['map_path']}")
            image.verify()

    comparison_path = OUTPUT_DIR / "scenario_comparison.csv"
    with comparison_path.open(newline="", encoding="utf-8") as source:
        csv_rows = list(csv.DictReader(source))
    if len(csv_rows) != len(scenarios):
        raise ValueError("Scenario comparison CSV row count is incorrect.")
    if len({row["scenario_id"] for row in csv_rows}) != len(csv_rows):
        raise ValueError("Scenario comparison CSV contains duplicate scenario IDs.")
    for saved_row, expected_row in zip(csv_rows, comparison_rows, strict=True):
        if (
            saved_row["scenario_id"] != expected_row["scenario_id"]
            or saved_row["scenario_geotiff_path"] != expected_row["scenario_geotiff_path"]
            or saved_row["scenario_map_path"] != expected_row["scenario_map_path"]
            or saved_row["temperature_change_estimated"].lower() != "false"
        ):
            raise ValueError("Scenario comparison CSV differs from generated results or caveats.")
        if not (ROOT / saved_row["scenario_geotiff_path"]).is_file() or not (
            ROOT / saved_row["scenario_map_path"]
        ).is_file():
            raise FileNotFoundError("Scenario comparison CSV references a missing raster or map.")
    composition_path = OUTPUT_DIR / "land_cover_composition.csv"
    with composition_path.open(newline="", encoding="utf-8") as source:
        class_rows = list(csv.DictReader(source))
    if len(class_rows) != len(scenarios) * len(LAND_COVER_NAMES):
        raise ValueError("Land-cover composition CSV does not include every class per scenario.")
    if len(comparison_rows) != len(scenarios) or len(composition_rows) != len(class_rows):
        raise ValueError("Generated scenario table counts are inconsistent.")
    rows_by_scenario: dict[str, list[dict[str, str]]] = {}
    for row in class_rows:
        rows_by_scenario.setdefault(row["scenario_id"], []).append(row)
    for scenario_id, rows in rows_by_scenario.items():
        class_codes = {int(row["class_code"]) for row in rows}
        if class_codes != set(LAND_COVER_NAMES):
            raise ValueError(f"Incomplete class composition for {scenario_id}.")
        for field in ("baseline", "proposed"):
            count_field = f"{field}_pixel_count"
            area_field = f"{field}_area_km2"
            percent_field = f"{field}_percent_of_valid_area"
            if sum(int(row[count_field]) for row in rows) != inputs["valid_pixels"]:
                raise ValueError(f"{field.title()} class counts do not sum for {scenario_id}.")
            if not np.isclose(
                sum(float(row[percent_field]) for row in rows),
                100.0,
                atol=1e-4,
            ):
                raise ValueError(f"{field.title()} class percentages do not sum for {scenario_id}.")
            for row in rows:
                expected_area = int(row[count_field]) * inputs["pixel_area_km2"]
                if not np.isclose(float(row[area_field]), expected_area, atol=1e-6):
                    raise ValueError(f"Incorrect class area for {scenario_id}.")
        if not np.isclose(
            sum(float(row["area_change_km2"]) for row in rows),
            0.0,
            atol=1e-6,
        ):
            raise ValueError(f"Class area changes do not conserve total area for {scenario_id}.")
    summary = json.loads(SUMMARY_JSON.read_text(encoding="utf-8"))
    if summary.get("temperature_change_estimated") is not False:
        raise ValueError("Scenario summary must explicitly state no temperature change is estimated.")
    report = REPORT_PATH.read_text(encoding="utf-8").lower()
    for required in (
        "no cooling temperature-reduction value is fabricated",
        "no numerical temperature reduction is available",
        "not observed future conditions",
        "land_cover_composition.csv",
    ):
        if required not in report:
            raise ValueError(f"Scenario documentation omits required caveat: {required}")
    return {
        "scenario_count": len(scenarios),
        "scenario_geotiffs": len(scenarios),
        "comparison_maps": len(scenarios),
        "composition_rows": len(class_rows),
        "valid_pixels": int(inputs["valid_pixels"]),
        "valid_area_km2": float(inputs["valid_pixels"] * inputs["pixel_area_km2"]),
    }


def run(
    *,
    percentages: Sequence[float] = DEFAULT_PERCENTAGES,
    interventions: Sequence[str] = tuple(SCENARIO_DEFINITIONS),
    overwrite: bool = False,
) -> dict[str, Any]:
    percentages = validate_percentages(percentages)
    if not interventions:
        raise ValueError("Select at least one intervention.")
    if len(set(interventions)) != len(interventions):
        raise ValueError("Intervention names must be unique.")
    unknown = sorted(set(interventions) - set(SCENARIO_DEFINITIONS))
    if unknown:
        raise ValueError("Unknown intervention(s): " + ", ".join(unknown))

    scenario_paths = [
        (
            RASTER_DIR / f"{_scenario_id(intervention, percentage)}.tif",
            MAP_DIR / f"{_scenario_id(intervention, percentage)}.png",
        )
        for intervention in interventions
        for percentage in percentages
    ]
    all_paths = [COMPARISON_CSV, COMPOSITION_CSV, SUMMARY_JSON, REPORT_PATH]
    all_paths.extend(path for pair in scenario_paths for path in pair)
    if not overwrite:
        existing = [str(path) for path in all_paths if path.exists()]
        if existing:
            raise FileExistsError(
                "Phase 9 outputs already exist: "
                + ", ".join(existing)
                + "; use --overwrite to replace matching Phase 9 outputs only."
            )

    inputs = load_phase8_inputs()
    candidate_masks, vegetation_distance = _prepare_candidate_masks(inputs)
    priority = _scenario_priority(inputs)
    component = inputs["components"]
    low_ndvi = component[COMPONENT_INDEX["low_ndvi"]]
    ndbi = component[COMPONENT_INDEX["ndbi"]]
    candidate_masks["built_up_heat_focus"] = (
        candidate_masks["built_up"] & candidate_masks["persistent_heat_focus"]
    )
    eligible_masks = {
        name: candidate_masks[definition["eligible_mask"]]
        for name, definition in SCENARIO_DEFINITIONS.items()
    }
    tie_breakers: dict[str, np.ndarray] = {
        "low_ndvi": low_ndvi,
        "ndbi": ndbi,
        "vegetation_proximity": -vegetation_distance,
    }
    comparison_rows: list[dict[str, Any]] = []
    comparison_csv_rows: list[list[object]] = []
    composition_csv_rows: list[list[object]] = []
    scenario_records: list[dict[str, Any]] = []

    for intervention in interventions:
        definition = SCENARIO_DEFINITIONS[intervention]
        eligible = eligible_masks[intervention] & inputs["valid"]
        tie_breaker = tie_breakers[definition["ranking_component"]]
        for percentage in percentages:
            scenario_id = _scenario_id(intervention, percentage)
            selected = select_pixels(
                eligible,
                percentage,
                inputs["score"],
                inputs["frequency"],
                priority,
                tie_breaker,
            )
            bands, proposed = scenario_raster_bands(
                inputs["land_cover"],
                inputs["valid"],
                eligible,
                selected,
                convert_to_vegetation=definition["cover_transition"],
            )
            raster_path = RASTER_DIR / f"{scenario_id}.tif"
            map_path = MAP_DIR / f"{scenario_id}.png"
            eligible_count = int(np.count_nonzero(eligible))
            selected_count = int(np.count_nonzero(selected))
            eligible_area = eligible_count * inputs["pixel_area_km2"]
            selected_area = selected_count * inputs["pixel_area_km2"]
            actual_coverage = (
                100.0 * selected_count / eligible_count if eligible_count else 0.0
            )
            composition = land_cover_composition(
                inputs["land_cover"],
                proposed,
                inputs["valid"],
                inputs["pixel_area_km2"],
            )
            baseline_vegetation = composition[1]["baseline_area_km2"]
            proposed_vegetation = composition[1]["proposed_area_km2"]
            changed_count = int(
                np.count_nonzero(inputs["valid"] & (inputs["land_cover"] != proposed))
            )
            row = {
                "scenario_id": scenario_id,
                "scenario_geotiff_path": str(raster_path.relative_to(ROOT)),
                "scenario_map_path": str(map_path.relative_to(ROOT)),
                "intervention_type": intervention,
                "intervention": definition["label"],
                "requested_percent_of_eligible": percentage,
                "eligible_pixel_count": eligible_count,
                "eligible_area_km2": eligible_area,
                "selected_pixel_count": selected_count,
                "selected_area_km2": selected_area,
                "actual_coverage_percent_of_eligible": actual_coverage,
                "coverage_percent_of_valid_area": (
                    100.0 * selected_count / inputs["valid_pixels"]
                    if inputs["valid_pixels"]
                    else 0.0
                ),
                "cover_transition_applied": bool(definition["cover_transition"]),
                "changed_land_cover_pixel_count": changed_count,
                "changed_land_cover_area_km2": changed_count * inputs["pixel_area_km2"],
                "baseline_vegetation_area_km2": baseline_vegetation,
                "proposed_vegetation_area_km2": proposed_vegetation,
                "vegetation_area_change_km2": round(
                    proposed_vegetation - baseline_vegetation,
                    6,
                ),
                "qualitative_cooling_potential": definition["qualitative_potential"],
                "temperature_change_estimated": False,
                "ranking_rule": (
                    "ascending screening priority; descending susceptibility score, "
                    "hotspot frequency, and intervention-specific tie-breaker; "
                    "raster order resolves exact ties"
                ),
            }
            comparison_rows.append(row)
            comparison_csv_rows.append(
                [
                    row["scenario_id"],
                    row["scenario_geotiff_path"],
                    row["scenario_map_path"],
                    row["intervention"],
                    f'{row["requested_percent_of_eligible"]:.2f}',
                    row["eligible_pixel_count"],
                    f'{row["eligible_area_km2"]:.6f}',
                    row["selected_pixel_count"],
                    f'{row["selected_area_km2"]:.6f}',
                    f'{row["actual_coverage_percent_of_eligible"]:.6f}',
                    f'{row["coverage_percent_of_valid_area"]:.6f}',
                    row["cover_transition_applied"],
                    row["changed_land_cover_pixel_count"],
                    f'{row["changed_land_cover_area_km2"]:.6f}',
                    f'{row["baseline_vegetation_area_km2"]:.6f}',
                    f'{row["proposed_vegetation_area_km2"]:.6f}',
                    f'{row["vegetation_area_change_km2"]:.6f}',
                    row["qualitative_cooling_potential"],
                    False,
                ]
            )
            composition_csv_rows.extend(
                _composition_rows(
                    scenario_id,
                    definition["label"],
                    percentage,
                    composition,
                )
            )
            write_raster(
                raster_path,
                bands,
                crs=inputs["crs"],
                transform=inputs["transform"],
                nodata=CLASS_NODATA,
                descriptions=SCENARIO_BAND_NAMES,
                tags={
                    "scenario_id": scenario_id,
                    "intervention": definition["label"],
                    "requested_percent_of_eligible": f"{percentage:g}",
                    "actual_coverage_percent_of_eligible": f"{actual_coverage:.8f}",
                    "eligible_pixel_count": str(eligible_count),
                    "selected_pixel_count": str(selected_count),
                    "cover_transition_applied": str(definition["cover_transition"]).lower(),
                    "cover_transition": (
                        "selected predicted built-up pixels to Vegetation"
                        if definition["cover_transition"]
                        else "none; categorical land cover retained"
                    ),
                    "temperature_change_modeled": "false",
                    "temperature_change_observed": "false",
                    "interpretation": "hypothetical spatial coverage; not available-site evidence",
                    "crs": "EPSG:32644",
                    "resolution": "30 m",
                    "no_data_policy": "outside GHMC or unassessed remains NoData 255",
                },
                overwrite=overwrite,
            )
            _save_scenario_map(
                inputs["land_cover"],
                proposed,
                selected,
                inputs["valid"],
                inputs,
                intervention=intervention,
                percentage=percentage,
                path=map_path,
                overwrite=overwrite,
            )
            scenario_records.append(
                {
                    "scenario_id": scenario_id,
                    "intervention": intervention,
                    "percentage": percentage,
                    "eligible": eligible,
                    "selected": selected,
                    "proposed": proposed,
                    "convert_to_vegetation": definition["cover_transition"],
                    "raster_path": raster_path,
                    "map_path": map_path,
                }
            )

    comparison_headers = [
        "scenario_id",
        "scenario_geotiff_path",
        "scenario_map_path",
        "intervention",
        "requested_percent_of_eligible",
        "eligible_pixel_count",
        "eligible_area_km2",
        "selected_pixel_count",
        "selected_area_km2",
        "actual_coverage_percent_of_eligible",
        "coverage_percent_of_valid_area",
        "cover_transition_applied",
        "changed_land_cover_pixel_count",
        "changed_land_cover_area_km2",
        "baseline_vegetation_area_km2",
        "proposed_vegetation_area_km2",
        "vegetation_area_change_km2",
        "qualitative_cooling_potential",
        "temperature_change_estimated",
    ]
    composition_headers = [
        "scenario_id",
        "intervention",
        "requested_percent_of_eligible",
        "class_code",
        "land_cover_class",
        "baseline_pixel_count",
        "baseline_area_km2",
        "baseline_percent_of_valid_area",
        "proposed_pixel_count",
        "proposed_area_km2",
        "proposed_percent_of_valid_area",
        "area_change_km2",
        "percentage_point_change",
    ]
    write_csv(
        COMPARISON_CSV,
        comparison_headers,
        comparison_csv_rows,
        overwrite=overwrite,
    )
    write_csv(
        COMPOSITION_CSV,
        composition_headers,
        composition_csv_rows,
        overwrite=overwrite,
    )

    summary: dict[str, Any] = {
        "generated_utc": datetime.now().astimezone().isoformat(),
        "study_area": "Greater Hyderabad Municipal Corporation, Telangana, India",
        "scenario_count": len(scenario_records),
        "interventions": list(interventions),
        "percentages": list(percentages),
        "temperature_model_available": False,
        "temperature_change_estimated": False,
        "temperature_change_observed": False,
        "interpretation": (
            "hypothetical intervention coverage and land-cover composition only; "
            "no temperature reduction modeled or claimed"
        ),
        "grid": {
            "crs": inputs["crs"].to_string(),
            "resolution_m": [float(abs(inputs["transform"].a)), float(abs(inputs["transform"].e))],
            "width": inputs["shape"][1],
            "height": inputs["shape"][0],
            "pixel_area_km2": inputs["pixel_area_km2"],
        },
        "valid_pixels": inputs["valid_pixels"],
        "valid_area_km2": inputs["valid_pixels"] * inputs["pixel_area_km2"],
        "valid_percent_of_ghmc_pixel_centers": (
            100.0 * inputs["valid_pixels"] / inputs["ghmc_pixel_centers"]
        ),
        "eligibility": {
            "susceptibility": "Phase 7 classes 4 or 5 (High or Very High)",
            "hotspot_frequency": f"at least {MIN_HOTSPOT_FREQUENCY} of 4 Landsat dates",
            "low_ndvi_risk_score_threshold": LOW_VEGETATION_RISK_THRESHOLD,
            "vegetation_proximity_m": PROXIMITY_METERS,
            "bare_land_and_agriculture_used": False,
        },
        "selection_policy": (
            "ceiling of requested percent of eligible pixels; deterministic ranking by "
            "Phase 7 priority, susceptibility score, hotspot frequency, then intervention "
            "specific indicator; raster order breaks ties"
        ),
        "area_interpretation": (
            "30 m pixel coverage is a hypothetical screening footprint, not confirmed "
            "available land, treatable parcel area, or roof area"
        ),
        "scenarios": comparison_rows,
        "output_paths": {
            "scenario_geotiffs": "data/processed/cooling_simulation/scenarios/",
            "scenario_maps": "data/processed/cooling_simulation/maps/",
            "scenario_comparison_csv": "data/processed/cooling_simulation/scenario_comparison.csv",
            "land_cover_composition_csv": "data/processed/cooling_simulation/land_cover_composition.csv",
            "report": "docs/COOLING_SIMULATION.md",
        },
    }
    write_json(SUMMARY_JSON, summary, overwrite=overwrite)
    write_text(REPORT_PATH, _report_text(summary), overwrite=overwrite)
    validation = validate_outputs(
        inputs,
        scenario_records,
        comparison_rows,
        composition_csv_rows,
    )
    summary["validation"] = validation
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--percentages",
        nargs="+",
        type=float,
        default=list(DEFAULT_PERCENTAGES),
        metavar="PERCENT",
        help="Requested share of each intervention's eligible cells (default: 5 10 20).",
    )
    parser.add_argument(
        "--interventions",
        nargs="+",
        choices=tuple(SCENARIO_DEFINITIONS),
        default=list(SCENARIO_DEFINITIONS),
        help="Intervention scenario types to generate (default: all five).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace matching Phase 9 scenario outputs only.",
    )
    arguments = parser.parse_args()
    summary = run(
        percentages=arguments.percentages,
        interventions=arguments.interventions,
        overwrite=arguments.overwrite,
    )
    print(json.dumps({key: value for key, value in summary.items() if key != "scenarios"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
