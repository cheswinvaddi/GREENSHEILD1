"""Compute temporal hotspot overlap, same-date index correlations, and class summaries."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.analysis.urban_heat_common import (  # noqa: E402
    CLASS_NODATA,
    INDEX_FORMULAS,
    INTENSITY_LABELS,
    LAND_COVER_NAMES,
    LAND_COVER_RASTER,
    OUTPUT_DIR,
    REPORT_PATH,
    boundary_mask,
    discover_scenes,
    load_projected_boundary,
    pearson_correlation,
    pixel_area_km2,
    write_csv,
    write_json,
    write_text,
)


ANALYSIS_PATH = OUTPUT_DIR / "analysis_metrics.json"
CORRELATIONS_PATH = OUTPUT_DIR / "lst_index_correlations.csv"
LAND_COVER_TEMPERATURE_PATH = OUTPUT_DIR / "lst_by_land_cover.csv"
PAIRWISE_PATH = OUTPUT_DIR / "hotspot_pairwise_comparison.csv"
LAND_COVER_METRICS_PATH = ROOT / "data/processed/land_cover/class_metrics.csv"


def _read_landsat_indices(
    reflectance: rasterio.io.DatasetReader,
    lst: np.ndarray,
    lst_valid: np.ndarray,
) -> dict[str, tuple[float, int]]:
    bands = reflectance.read().astype(np.float32, copy=False)
    if reflectance.nodata is None:
        reflectance_valid = np.isfinite(bands)
    else:
        reflectance_valid = np.isfinite(bands) & (bands != reflectance.nodata)
    band_indices = {name: index for index, name in enumerate(reflectance.descriptions)}
    if set(band_indices) != {"SR_B2", "SR_B3", "SR_B4", "SR_B5", "SR_B6"}:
        raise ValueError(f"Unexpected Landsat reflectance bands: {reflectance.descriptions}")

    correlations: dict[str, tuple[float, int]] = {}
    for name, (first_name, second_name, _) in INDEX_FORMULAS.items():
        first_index = band_indices[first_name]
        second_index = band_indices[second_name]
        first = bands[first_index]
        second = bands[second_index]
        denominator = first + second
        numerator = first - second
        ratio = np.full(lst.shape, np.nan, dtype=np.float32)
        input_valid = (
            lst_valid
            & reflectance_valid[first_index]
            & reflectance_valid[second_index]
            & np.isfinite(denominator)
            & (denominator > 1e-8)
        )
        np.divide(numerator, denominator, out=ratio, where=input_valid)
        valid = input_valid & np.isfinite(ratio) & (ratio >= -1.0) & (ratio <= 1.0)
        ratio[~valid] = np.nan
        correlations[name] = pearson_correlation(lst, ratio, valid)
    return correlations


def _read_land_cover_metrics() -> dict[str, float]:
    if not LAND_COVER_METRICS_PATH.is_file():
        raise FileNotFoundError(
            f"Phase 5 class metrics are required to document model limitations: "
            f"{LAND_COVER_METRICS_PATH}"
        )
    with LAND_COVER_METRICS_PATH.open(newline="", encoding="utf-8") as source:
        records = {row["Class"]: float(row["Precision"]) for row in csv.DictReader(source)}
    return records


def analyze(*, overwrite: bool = False) -> dict[str, Any]:
    for path in (
        ANALYSIS_PATH,
        CORRELATIONS_PATH,
        LAND_COVER_TEMPERATURE_PATH,
        PAIRWISE_PATH,
    ):
        if path.exists() and not overwrite:
            raise FileExistsError(
                f"Output already exists: {path}; use --overwrite to replace Phase 6 outputs."
            )
    scenes = discover_scenes()
    scene_summary = json.loads(
        (OUTPUT_DIR / "scene_statistics.json").read_text(encoding="utf-8")
    )
    scene_by_date = {item["date"]: item for item in scene_summary["scenes"]}
    if set(scene_by_date) != {scene.date for scene in scenes}:
        raise ValueError("Prepared LST statistics do not match discovered acquisition dates.")

    with rasterio.open(scenes[0].lst_path) as reference:
        geometry = load_projected_boundary(reference.crs)
        inside = boundary_mask(
            geometry,
            (reference.height, reference.width),
            reference.transform,
        )
        area_per_pixel = pixel_area_km2(reference.transform)
        grid = {
            "crs": reference.crs.to_string(),
            "resolution_m": [float(value) for value in reference.res],
            "width": reference.width,
            "height": reference.height,
            "transform": tuple(reference.transform),
            "pixel_area_km2": area_per_pixel,
        }

    correlation_results: list[dict[str, Any]] = []
    correlation_rows: list[list[object]] = []
    for scene in scenes:
        with rasterio.open(scene.lst_path) as lst_ds, rasterio.open(
            scene.reflectance_path
        ) as reflectance_ds:
            if (
                lst_ds.crs != rasterio.crs.CRS.from_epsg(32644)
                or reflectance_ds.transform != lst_ds.transform
                or reflectance_ds.shape != lst_ds.shape
                or reflectance_ds.crs != lst_ds.crs
            ):
                raise ValueError(f"Unaligned LST/reflectance grids for {scene.date}.")
            lst = lst_ds.read(1).astype(np.float32, copy=False)
            lst_valid = np.isfinite(lst)
            if lst_ds.nodata is not None:
                lst_valid &= lst != lst_ds.nodata
            lst_valid &= inside
            correlations = _read_landsat_indices(
                reflectance_ds,
                lst,
                lst_valid,
            )
        for index_name, (coefficient, sample_count) in correlations.items():
            result = {
                "date": scene.date,
                "index": index_name,
                "pearson_r": coefficient,
                "sample_count": sample_count,
                "index_formula": INDEX_FORMULAS[index_name][2],
                "lst_source": str(scene.lst_path.relative_to(ROOT)),
                "index_source": str(scene.reflectance_path.relative_to(ROOT)),
            }
            correlation_results.append(result)
            correlation_rows.append(
                [scene.date, index_name, f"{coefficient:.8f}", sample_count, result["index_formula"]]
            )

    with rasterio.open(scenes[0].lst_path) as reference, rasterio.open(
        LAND_COVER_RASTER
    ) as land_cover_ds:
        if (
            land_cover_ds.crs is None
            or land_cover_ds.crs.to_epsg() != 32644
            or land_cover_ds.res != (20.0, 20.0)
            or land_cover_ds.count != 1
            or land_cover_ds.nodata != 0
        ):
            raise ValueError("Expected Phase 5 class raster in EPSG:32644 at 20 m with NoData 0.")
        land_cover_30m = np.zeros(
            (reference.height, reference.width),
            dtype=np.uint8,
        )
        reproject(
            source=rasterio.band(land_cover_ds, 1),
            destination=land_cover_30m,
            src_transform=land_cover_ds.transform,
            src_crs=land_cover_ds.crs,
            src_nodata=CLASS_NODATA,
            dst_transform=reference.transform,
            dst_crs=reference.crs,
            dst_nodata=CLASS_NODATA,
            resampling=Resampling.nearest,
            init_dest_nodata=True,
        )
    land_cover_30m[~inside] = CLASS_NODATA
    land_cover_valid_pixels = int(
        np.count_nonzero(
            inside & np.isin(land_cover_30m, tuple(LAND_COVER_NAMES))
        )
    )
    if land_cover_valid_pixels == 0:
        raise ValueError("Phase 5 land-cover raster has no classified pixels inside GHMC.")

    land_cover_results: list[dict[str, Any]] = []
    land_cover_rows: list[list[object]] = []
    for scene in scenes:
        with rasterio.open(scene.lst_path) as dataset:
            lst = dataset.read(1).astype(np.float32, copy=False)
            valid_lst = np.isfinite(lst)
            if dataset.nodata is not None:
                valid_lst &= lst != dataset.nodata
            valid_lst &= inside
        for class_id, class_name in LAND_COVER_NAMES.items():
            mask = valid_lst & (land_cover_30m == class_id)
            values = lst[mask].astype(np.float64)
            result = {
                "date": scene.date,
                "class_id": class_id,
                "class_name": class_name,
                "pixel_count": int(values.size),
                "mean_c": float(values.mean()) if values.size else None,
                "median_c": float(np.median(values)) if values.size else None,
                "p10_c": float(np.quantile(values, 0.10)) if values.size else None,
                "p25_c": float(np.quantile(values, 0.25)) if values.size else None,
                "p75_c": float(np.quantile(values, 0.75)) if values.size else None,
                "p90_c": float(np.quantile(values, 0.90)) if values.size else None,
                "land_cover_alignment": (
                    "nearest-neighbour transfer from Phase 5 20 m grid to the "
                    "native Landsat 30 m grid"
                ),
            }
            land_cover_results.append(result)
            land_cover_rows.append(
                [
                    scene.date,
                    class_id,
                    class_name,
                    values.size,
                    "" if not values.size else f"{values.mean():.5f}",
                    "" if not values.size else f"{np.median(values):.5f}",
                    "" if not values.size else f"{np.quantile(values, 0.10):.5f}",
                    "" if not values.size else f"{np.quantile(values, 0.25):.5f}",
                    "" if not values.size else f"{np.quantile(values, 0.75):.5f}",
                    "" if not values.size else f"{np.quantile(values, 0.90):.5f}",
                ]
            )

    pairwise_results: list[dict[str, Any]] = []
    pairwise_rows: list[list[object]] = []
    for left_index, left_scene in enumerate(scenes):
        left_path = OUTPUT_DIR / f"hotspots_{left_scene.date}.tif"
        with rasterio.open(left_path) as left_dataset:
            left = left_dataset.read(1)
            for right_scene in scenes[left_index + 1 :]:
                right_path = OUTPUT_DIR / f"hotspots_{right_scene.date}.tif"
                with rasterio.open(right_path) as right_dataset:
                    if (
                        right_dataset.crs != left_dataset.crs
                        or right_dataset.transform != left_dataset.transform
                        or right_dataset.shape != left_dataset.shape
                    ):
                        raise ValueError("Hotspot masks do not share the common 30 m grid.")
                    right = right_dataset.read(1)
                valid_pair = (
                    (left != left_dataset.nodata)
                    & (right != CLASS_NODATA)
                    & inside
                )
                left_hot = left == 1
                right_hot = right == 1
                intersection = int(np.count_nonzero(valid_pair & left_hot & right_hot))
                union = int(np.count_nonzero(valid_pair & (left_hot | right_hot)))
                common_pixels = int(np.count_nonzero(valid_pair))
                jaccard = float(intersection / union) if union else 0.0
                result = {
                    "date_a": left_scene.date,
                    "date_b": right_scene.date,
                    "common_valid_pixels": common_pixels,
                    "intersection_pixels": intersection,
                    "union_pixels": union,
                    "intersection_area_km2": intersection * area_per_pixel,
                    "union_area_km2": union * area_per_pixel,
                    "jaccard_index": jaccard,
                    "jaccard_percent": 100.0 * jaccard,
                }
                pairwise_results.append(result)
                pairwise_rows.append(
                    [
                        result["date_a"],
                        result["date_b"],
                        common_pixels,
                        intersection,
                        union,
                        f"{result['intersection_area_km2']:.5f}",
                        f"{result['union_area_km2']:.5f}",
                        f"{jaccard:.6f}",
                        f"{100 * jaccard:.3f}",
                    ]
                )

    class_precision = _read_land_cover_metrics()
    metrics: dict[str, Any] = {
        "study_area": "GHMC, Hyderabad, Telangana, India",
        "grid": grid,
        "land_cover_alignment": {
            "source_resolution_m": 20,
            "analysis_resolution_m": 30,
            "resampling": "nearest neighbour for categorical values",
            "classified_pixels_inside_ghmc": land_cover_valid_pixels,
            "classified_percent_of_ghmc_pixel_centers": (
                100.0 * land_cover_valid_pixels / int(np.count_nonzero(inside))
            ),
            "no_data_handling": (
                "unclassified source pixels remain unclassified; no edge filling"
            ),
        },
        "observation_dates": [scene.date for scene in scenes],
        "observation_window_days": scene_summary["date_window_days"],
        "scene_statistics": scene_summary["scenes"],
        "hotspot_persistence": scene_summary["persistence"],
        "hotspot_pairwise_comparison": pairwise_results,
        "lst_index_correlations": correlation_results,
        "lst_by_land_cover": land_cover_results,
        "land_cover_phase5_precision": class_precision,
        "temporal_interpretation": (
            "Four snapshots from 2025-04-14 through 2025-05-08; no long-term "
            "trend is inferred."
        ),
        "temperature_interpretation": (
            "Landsat Level-2 land surface temperature in Celsius, not near-surface "
            "or atmospheric air temperature."
        ),
        "correlation_interpretation": (
            "Pearson associations use date-matched Landsat surface reflectance "
            "indices and LST; correlation does not establish causation."
        ),
        "land_cover_interpretation": (
            "Phase 5 land cover is a Sentinel-derived 2025-05-07 classification "
            "aligned to Landsat 30 m by nearest neighbour. Its reported bare-land "
            "and agricultural precision are weak; class comparisons are exploratory."
        ),
        "sentinel_indices_note": (
            "The existing Sentinel indices are from 2025-05-07. They were not used "
            "for the date-matched correlations because Landsat surface reflectance "
            "provides corresponding indices on each LST acquisition date."
        ),
        "files": {
            "scene_statistics": "data/processed/urban_heat/scene_statistics.json",
            "correlations": str(CORRELATIONS_PATH.relative_to(ROOT)),
            "land_cover_temperature": str(LAND_COVER_TEMPERATURE_PATH.relative_to(ROOT)),
            "pairwise_hotspots": str(PAIRWISE_PATH.relative_to(ROOT)),
            "analysis_metrics": str(ANALYSIS_PATH.relative_to(ROOT)),
        },
    }

    write_csv(
        CORRELATIONS_PATH,
        ["Acquisition date", "Index", "Pearson r", "Valid pixel pairs", "Formula"],
        correlation_rows,
        overwrite=overwrite,
    )
    write_csv(
        LAND_COVER_TEMPERATURE_PATH,
        [
            "Acquisition date",
            "Class ID",
            "Land-cover class",
            "Valid pixels",
            "Mean LST C",
            "Median LST C",
            "P10 LST C",
            "P25 LST C",
            "P75 LST C",
            "P90 LST C",
        ],
        land_cover_rows,
        overwrite=overwrite,
    )
    write_csv(
        PAIRWISE_PATH,
        [
            "Date A",
            "Date B",
            "Common valid pixels",
            "Intersection pixels",
            "Union pixels",
            "Intersection km2",
            "Union km2",
            "Jaccard index",
            "Jaccard percent",
        ],
        pairwise_rows,
        overwrite=overwrite,
    )
    write_json(ANALYSIS_PATH, metrics, overwrite=overwrite)
    return metrics


def write_report(metrics: dict[str, Any], *, overwrite: bool = False) -> None:
    if REPORT_PATH.exists() and not overwrite:
        raise FileExistsError(
            f"Output already exists: {REPORT_PATH}; use --overwrite to replace it."
        )
    scene_lines = [
        "| Date | Valid pixels (% GHMC) | Masked/invalid (% GHMC) | Mean °C | Median °C | SD °C | Min–max °C | "
        "Hotspot threshold °C | Hotspot area km² | Hotspot % valid |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for scene in metrics["scene_statistics"]:
        scene_lines.append(
            f"| {scene['date']} | {scene['valid_pixels']:,} "
            f"({scene['valid_percent_of_ghmc_pixel_centers']:.2f}%) | "
            f"{scene['masked_or_invalid_percent_of_ghmc_pixel_centers']:.2f}% | "
            f"{scene['mean_c']:.2f} | {scene['median_c']:.2f} | "
            f"{scene['std_c_population']:.2f} | {scene['min_c']:.2f}–"
            f"{scene['max_c']:.2f} | {scene['hotspot_threshold_c']:.2f} | "
            f"{scene['hotspot_area_km2']:.2f} | "
            f"{scene['hotspot_percent_of_valid_pixels']:.2f}% |"
        )
    pairwise_lines = [
        "| Date A | Date B | Common valid pixels | Intersection km² | Union km² | Jaccard |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for result in metrics["hotspot_pairwise_comparison"]:
        pairwise_lines.append(
            f"| {result['date_a']} | {result['date_b']} | "
            f"{result['common_valid_pixels']:,} | "
            f"{result['intersection_area_km2']:.2f} | "
            f"{result['union_area_km2']:.2f} | "
            f"{result['jaccard_index']:.3f} |"
        )
    correlation_lines = [
        "| Date | Index | Pearson r | Valid pixel pairs |",
        "|---|---|---:|---:|",
    ]
    for result in metrics["lst_index_correlations"]:
        correlation_lines.append(
            f"| {result['date']} | {result['index']} | "
            f"{result['pearson_r']:.4f} | {result['sample_count']:,} |"
        )
    land_cover_lines = [
        "| Date | Land-cover class | Pixels | Mean °C | Median °C | P10–P90 °C |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for result in metrics["lst_by_land_cover"]:
        if result["pixel_count"] == 0:
            land_cover_lines.append(
                f"| {result['date']} | {result['class_name']} | 0 | — | — | — |"
            )
        else:
            land_cover_lines.append(
                f"| {result['date']} | {result['class_name']} | "
                f"{result['pixel_count']:,} | {result['mean_c']:.2f} | "
                f"{result['median_c']:.2f} | {result['p10_c']:.2f}–"
                f"{result['p90_c']:.2f} |"
            )
    persistence = metrics["hotspot_persistence"]
    lines = [
        "# Phase 6 — Urban heat island hotspot analysis",
        "",
        "## Scope and interpretation",
        "",
        "- Study area: GHMC, Hyderabad, Telangana.",
        "- Input: four validated Landsat 8/9 Collection 2 Level-2 LST scenes "
        "acquired on 2025-04-14, 2025-04-22, 2025-04-30 and 2025-05-08.",
        "- Observation period: 24 days. These are four pre-monsoon snapshots, "
        "not a climatology or long-term temperature trend.",
        "- Temperature is satellite-retrieved **land surface temperature (LST)** "
        "in °C; it is not atmospheric or near-surface air temperature.",
        "- Scene-relative hotspot maps identify warm pixels within each GHMC "
        "scene. They do not measure an absolute urban-versus-rural heat island "
        "intensity against an external rural reference.",
        "- The land-cover comparison uses the Phase 5 2025-05-07 map. Its "
        "bare-land precision is "
        f"{metrics['land_cover_phase5_precision'].get('Bare land', float('nan')):.3f} "
        "and agricultural-land precision is "
        f"{metrics['land_cover_phase5_precision'].get('Agricultural land', float('nan')):.3f}; "
        "temperature distributions by class are exploratory.",
        "",
        "## Method and thresholds",
        "",
        "For each acquisition, calculate the mean and population standard "
        "deviation over valid GHMC pixel centres. The anomaly is "
        "`LST - scene_mean`; the standardized anomaly is "
        "`z = (LST - scene_mean) / scene_population_standard_deviation`. "
        "No valid temperatures are imputed or outlier-trimmed.",
        "",
        "| Category | Scene-relative threshold |",
        "|---|---|",
    ]
    lines.extend(
        f"| {class_id} — {label} | {label.split('(')[-1].rstrip(')')} |"
        for class_id, label in INTENSITY_LABELS.items()
    )
    lines.extend(
        [
            "",
            "The binary hotspot threshold is **z ≥ 1.0**. Hotspot areas use "
            "30 m × 30 m pixel areas and are reported both as a share of valid "
            "pixels and relative to the projected GHMC polygon. Invalid/cloud "
            "pixels and pixels outside GHMC remain NoData.",
            "",
            "All four LST scenes have the same EPSG:32644, 30 m transform, shape "
            "(1350 × 995), so temporal masks are compared directly without "
            "resampling. The 20 m Phase 5 categorical map is transferred to the "
            "30 m Landsat grid using nearest neighbour for class summaries only.",
            "",
            "## Scene statistics and hotspot area",
            "",
            *scene_lines,
            "",
            "Hotspot-area percentages in the final column use each scene's valid "
            "GHMC pixel count. Area relative to the GHMC polygon can be slightly "
            "affected by raster pixel-centre inclusion at the boundary.",
            "",
            "## Extreme values and inherited QA concerns",
            "",
            "The Phase 4 validation traced the minimum and maximum from each "
            "scene back to ST_B10 and independently recomputed the temperatures. "
            "The inspected extrema had no QA_PIXEL cloud, shadow, or snow flags "
            "and no ST_B10 saturation flag; the observed range of roughly "
            "29–55 °C was retained without trimming. That validation also found "
            "several scene minima with ST_QA uncertainty around 5.7–6.4 K and "
            "only 110–340 m from the nearest cloud-distance feature. These "
            "otherwise QA-valid pixels warrant caution and may have elevated "
            "retrieval uncertainty. See "
            "[the Phase 4 scientific validation](SCIENTIFIC_VALIDATION.md) for "
            "the per-date source-DN and QA evidence.",
            "",
            "## Persistence and date-to-date overlap",
            "",
            f"Persistent means a pixel is a hotspot on at least "
            f"{persistence['minimum_hot_observations']} of "
            f"{persistence['total_observations']} acquisitions **and has valid "
            "LST on all four dates**. The all-date common-valid area is "
            f"{persistence['valid_all_four_dates_area_km2']:.2f} km²; "
            f"{persistence['persistent_hotspot_area_km2']:.2f} km² meet the "
            f"persistence rule ({persistence['persistent_percent_of_common_valid_pixels']:.2f}% "
            "of common-valid pixels).",
            "",
            *pairwise_lines,
            "",
            "Pairwise Jaccard is hotspot intersection divided by hotspot union, "
            "computed only where both dates have valid LST. These comparisons "
            "describe spatial overlap across this short acquisition window, not "
            "persistence over seasons or years.",
            "",
            "## LST and date-matched spectral-index correlations",
            "",
            "Pearson correlations use each Landsat scene's own surface-reflectance "
            "bands and LST on the same 30 m grid and acquisition date. NDVI uses "
            "SR_B5/SR_B4, NDBI uses SR_B6/SR_B5, and NDWI uses the green–NIR "
            "SR_B3/SR_B5 variant. Denominators must be positive and ratios must "
            "fall within [-1, 1]. Only valid paired pixels are included.",
            "",
            *correlation_lines,
            "",
            "The already-processed Sentinel indices are from 2025-05-07 and are "
            "not used for these date-matched correlations; Landsat surface "
            "reflectance provides same-date predictors for each LST scene. "
            "Correlation does not imply causation and does not control for "
            "land-cover, moisture, weather, or acquisition effects.",
            "",
            "## LST distributions by Phase 5 land-cover class",
            "",
            "The Phase 5 20 m class map is transferred to the 30 m Landsat grid "
            "with nearest-neighbour sampling. Class values are model predictions, "
            "not field observations. The Phase 5 report documents a four-year "
            "WorldCover training-label offset and weak precision for bare land "
            "and agriculture; these summaries inherit those uncertainties. "
            f"Classified map pixels cover "
            f"{metrics['land_cover_alignment']['classified_percent_of_ghmc_pixel_centers']:.2f}% "
            "of GHMC pixel centres; unclassified or uncovered pixels remain "
            "excluded rather than being edge-filled.",
            "",
            *land_cover_lines,
            "",
            "## Visualizations",
            "",
            "- Four scene heat-intensity maps: `data/processed/visualizations/heat_intensity_YYYY-MM-DD.png`.",
            "- Four-scene overview: "
            "[urban_heat_overview.png](../data/processed/visualizations/urban_heat_overview.png).",
            "- Persistent hotspot map: "
            "[persistent_hotspots.png](../data/processed/visualizations/persistent_hotspots.png).",
            "- Date-matched correlation heatmap: "
            "[lst_index_correlations.png](../data/processed/visualizations/lst_index_correlations.png).",
            "- Land-cover temperature distributions: "
            "[lst_landcover_distributions.png](../data/processed/visualizations/lst_landcover_distributions.png).",
            "",
            "## Outputs and scientific limitations",
            "",
            "- Float anomaly/z-score GeoTIFFs, five-class intensity GeoTIFFs, "
            "binary hotspot GeoTIFFs, persistence-frequency and persistent-hotspot "
            "GeoTIFFs are in `data/processed/urban_heat/`.",
            "- GeoTIFF outputs use EPSG:32644 and the native Landsat 30 m grid; "
            "source NoData, cloud-masked pixels and pixels outside GHMC remain "
            "NoData.",
            "- Scene-relative thresholds are statistical descriptions, not "
            "universal physiological or regulatory heat thresholds.",
            "- Four observations spanning 24 days cannot establish long-term "
            "warming, trends, seasonal climatology, causal effects, or the "
            "frequency of heat events.",
            "- Satellite LST represents radiometric surface temperature at "
            "overpass; it can differ substantially from human-height air "
            "temperature and depends on surface emissivity and conditions.",
            "- Land-cover class comparisons and their area interpretation are "
            "limited by the Phase 5 model's weak bare-land and agricultural "
            "precision. No causal inference is made from the correlations.",
            "",
            "Machine-readable statistics and comparison tables are saved in "
            "`data/processed/urban_heat/analysis_metrics.json` and the adjacent "
            "CSV files. The original validated Phase 3–5 rasters, reports and "
            "visualizations are not modified.",
            "",
        ]
    )
    write_text(REPORT_PATH, "\n".join(lines), overwrite=overwrite)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    metrics = analyze(overwrite=args.overwrite)
    write_report(metrics, overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
