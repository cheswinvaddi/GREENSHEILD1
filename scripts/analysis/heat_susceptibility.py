"""Build and validate an exploratory, GIS-based urban heat susceptibility overlay."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
from matplotlib.colors import BoundaryNorm, ListedColormap
from mpl_toolkits.axes_grid1.anchored_artists import AnchoredSizeBar
from rasterio.enums import Resampling
from rasterio.features import geometry_mask, rasterize
from rasterio.warp import reproject
from shapely.geometry import mapping
from shapely.geometry.base import BaseGeometry

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.analysis.urban_heat_common import (  # noqa: E402
    BOUNDARY_PATH,
    CLASS_NODATA,
    EXPECTED_CRS,
    FLOAT_NODATA,
    LAND_COVER_NAMES,
    discover_scenes,
    load_projected_boundary,
    pixel_area_km2,
    write_csv,
    write_json,
    write_raster,
    write_text,
)


OUTPUT_DIR = ROOT / "data/processed/heat_susceptibility"
REPORT_PATH = ROOT / "docs/HEAT_SUSCEPTIBILITY.md"
LAND_COVER_PATH = ROOT / "data/processed/land_cover/land_cover_2025-05-07.tif"
PHASE5_METRICS_PATH = ROOT / "data/processed/land_cover/class_metrics.csv"
WARD_BOUNDARY_PATH = ROOT / "data/raw/boundaries/ghmc-wards.geojson"
PERSISTENCE_PATH = ROOT / "data/processed/urban_heat/hotspot_persistence_frequency.tif"

INDEX_DIRECTORIES = {
    "NDVI": ROOT / "data/processed/sentinel/ndvi",
    "NDBI": ROOT / "data/processed/sentinel/ndbi",
    "NDWI": ROOT / "data/processed/sentinel/ndwi",
}
INDEX_WEIGHTS = {
    "lst_percentile": 0.35,
    "low_ndvi": 0.20,
    "ndbi": 0.15,
    "low_ndwi": 0.10,
    "land_cover": 0.10,
    "hotspot_frequency": 0.10,
}
LAND_COVER_SCORES = {
    1: 1.0,
    2: 0.2,
    3: 0.0,
    4: 0.8,
    5: 0.4,
}
SUSCEPTIBILITY_LABELS = {
    1: "Very Low",
    2: "Low",
    3: "Moderate",
    4: "High",
    5: "Very High",
}
SUSCEPTIBILITY_COLORS = {
    1: "#2c7bb6",
    2: "#abd9e9",
    3: "#ffffbf",
    4: "#fdae61",
    5: "#d7191c",
}
CLASS_THRESHOLDS = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
MIN_VALID_LST_DATES = 3
PERCENTILE_LOW = 2.0
PERCENTILE_HIGH = 98.0
INDEX_RESAMPLING = Resampling.bilinear


def percentile_rank(values: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Return empirical 0–1 ranks for valid observations; invalid cells stay NaN."""
    if values.shape != valid.shape:
        raise ValueError("Values and validity mask must have matching shapes.")
    usable = valid & np.isfinite(values)
    if not np.any(usable):
        raise ValueError("Cannot calculate percentile ranks without valid observations.")
    ordered = np.sort(values[usable].astype(np.float64, copy=False))
    result = np.full(values.shape, np.nan, dtype=np.float32)
    result[usable] = (
        np.searchsorted(ordered, values[usable], side="right") / ordered.size
    ).astype(np.float32)
    return result


def robust_normalize(
    values: np.ndarray,
    valid: np.ndarray,
    *,
    low_percentile: float = PERCENTILE_LOW,
    high_percentile: float = PERCENTILE_HIGH,
    invert: bool = False,
) -> tuple[np.ndarray, dict[str, float | int]]:
    """Clip to valid-data percentile limits and linearly scale to [0, 1]."""
    if values.shape != valid.shape:
        raise ValueError("Values and validity mask must have matching shapes.")
    if not 0 <= low_percentile < high_percentile <= 100:
        raise ValueError("Normalization percentiles must satisfy 0 <= low < high <= 100.")
    usable = valid & np.isfinite(values)
    sample = values[usable].astype(np.float64, copy=False)
    if sample.size < 2:
        raise ValueError("Robust normalization requires at least two valid values.")
    lower, upper = np.quantile(sample, [low_percentile / 100, high_percentile / 100])
    if not np.isfinite(lower) or not np.isfinite(upper) or upper <= lower:
        raise ValueError("Normalization percentile limits are not distinct finite values.")
    normalized = np.full(values.shape, np.nan, dtype=np.float32)
    scaled = np.clip((values[usable] - lower) / (upper - lower), 0.0, 1.0)
    if invert:
        scaled = 1.0 - scaled
    normalized[usable] = scaled.astype(np.float32)
    metadata: dict[str, float | int] = {
        "lower_percentile": low_percentile,
        "upper_percentile": high_percentile,
        "lower_value": float(lower),
        "upper_value": float(upper),
        "valid_pixels": int(sample.size),
    }
    return normalized, metadata


def classify_susceptibility(
    scores: np.ndarray,
    valid: np.ndarray,
) -> np.ndarray:
    if scores.shape != valid.shape:
        raise ValueError("Susceptibility scores and mask must have matching shapes.")
    if np.any(valid & (~np.isfinite(scores) | (scores < 0.0) | (scores > 1.0))):
        raise ValueError("Valid susceptibility scores must be finite and within [0, 1].")
    classes = np.full(scores.shape, CLASS_NODATA, dtype=np.uint8)
    classes[valid] = np.minimum(
        np.floor(scores[valid] * 5).astype(np.uint8) + 1,
        5,
    )
    return classes


def weighted_overlay(
    components: np.ndarray,
    valid: np.ndarray,
    weights: dict[str, float] = INDEX_WEIGHTS,
) -> np.ndarray:
    if components.ndim != 3 or components.shape[1:] != valid.shape:
        raise ValueError("Components must be (indicators, rows, columns) and match the mask.")
    if components.shape[0] != len(weights):
        raise ValueError("The number of components must equal the number of weights.")
    weight_values = np.asarray(list(weights.values()), dtype=np.float64)
    if (
        np.any(~np.isfinite(weight_values))
        or np.any(weight_values < 0.0)
        or not np.isclose(weight_values.sum(), 1.0)
    ):
        raise ValueError("Weights must be finite, non-negative, and sum to one.")
    if np.any(valid[np.newaxis, :, :] & (~np.isfinite(components) | (components < 0) | (components > 1))):
        raise ValueError("Valid normalized indicators must be finite and within [0, 1].")
    score = np.full(valid.shape, np.nan, dtype=np.float32)
    score[valid] = np.tensordot(
        weight_values,
        components[:, valid].astype(np.float64, copy=False),
        axes=(0, 0),
    ).astype(np.float32)
    return score


def _find_one(directory: Path, pattern: str) -> Path:
    matches = sorted(directory.glob(pattern))
    if len(matches) != 1:
        raise FileNotFoundError(
            f"Expected exactly one {pattern} in {directory}, found {len(matches)}."
        )
    return matches[0]


def _valid_mask(values: np.ndarray, nodata: int | float | None) -> np.ndarray:
    valid = np.isfinite(values)
    if nodata is not None:
        valid &= values != nodata
    return valid


def _read_reprojected_index(
    name: str,
    reference: rasterio.io.DatasetReader,
    inside: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    source_path = _find_one(INDEX_DIRECTORIES[name], f"*SAFE_{name}.tif")
    with rasterio.open(source_path) as source:
        if (
            source.count != 1
            or source.crs is None
            or source.crs.to_epsg() != EXPECTED_CRS.to_epsg()
            or source.res != (20.0, 20.0)
        ):
            raise ValueError(f"{name} must be a one-band 20 m EPSG:32644 raster: {source_path}")
        source_values = source.read(1)
        aligned = np.full(reference.shape, FLOAT_NODATA, dtype=np.float32)
        reproject(
            source=source_values,
            destination=aligned,
            src_transform=source.transform,
            src_crs=source.crs,
            src_nodata=source.nodata,
            dst_transform=reference.transform,
            dst_crs=reference.crs,
            dst_nodata=FLOAT_NODATA,
            resampling=INDEX_RESAMPLING,
            init_dest_nodata=True,
        )
        aligned_valid = _valid_mask(aligned, FLOAT_NODATA) & inside
        if not np.any(aligned_valid):
            raise ValueError(f"{name} has no valid GHMC pixels after alignment.")
        return aligned, aligned_valid, {
            "path": str(source_path.relative_to(ROOT)),
            "acquisition_date": source.tags().get("acquisition_date", "2025-05-07"),
            "source_crs": source.crs.to_string(),
            "source_resolution_m": [float(x) for x in source.res],
            "source_dimensions": [source.height, source.width],
            "resampling_to_analysis_grid": INDEX_RESAMPLING.name,
            "valid_pixels_after_alignment": int(np.count_nonzero(aligned_valid)),
        }


def _read_land_cover(
    reference: rasterio.io.DatasetReader,
    inside: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    with rasterio.open(LAND_COVER_PATH) as source:
        if (
            source.count != 1
            or source.crs is None
            or source.crs.to_epsg() != EXPECTED_CRS.to_epsg()
            or source.res != (20.0, 20.0)
            or source.nodata != 0
        ):
            raise ValueError("Phase 5 land cover must be 20 m EPSG:32644 with NoData 0.")
        aligned = np.zeros(reference.shape, dtype=np.uint8)
        reproject(
            source=rasterio.band(source, 1),
            destination=aligned,
            src_transform=source.transform,
            src_crs=source.crs,
            src_nodata=source.nodata,
            dst_transform=reference.transform,
            dst_crs=reference.crs,
            dst_nodata=0,
            resampling=Resampling.nearest,
            init_dest_nodata=True,
        )
        valid = np.isin(aligned, tuple(LAND_COVER_NAMES)) & inside
        if not np.any(valid):
            raise ValueError("Phase 5 land-cover raster has no classified GHMC pixels.")
        scores = np.full(reference.shape, np.nan, dtype=np.float32)
        for class_id, class_score in LAND_COVER_SCORES.items():
            scores[valid & (aligned == class_id)] = class_score
        return scores, valid, {
            "path": str(LAND_COVER_PATH.relative_to(ROOT)),
            "source_resolution_m": [float(x) for x in source.res],
            "source_dimensions": [source.height, source.width],
            "class_scores": {
                LAND_COVER_NAMES[class_id]: score
                for class_id, score in LAND_COVER_SCORES.items()
            },
            "resampling_to_analysis_grid": "nearest",
            "valid_pixels_after_alignment": int(np.count_nonzero(valid)),
        }


def _read_persistence(
    reference: rasterio.io.DatasetReader,
    inside: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    with rasterio.open(PERSISTENCE_PATH) as source:
        if (
            source.count != 1
            or source.crs != reference.crs
            or source.transform != reference.transform
            or source.shape != reference.shape
            or source.nodata != CLASS_NODATA
        ):
            raise ValueError("Phase 6 persistent hotspot frequency is not on the Landsat grid.")
        values = source.read(1)
        valid = _valid_mask(values, source.nodata) & inside
        if np.any(valid & ((values < 0) | (values > 4))):
            raise ValueError("Persistent hotspot frequency must contain values from 0 to 4.")
        if not np.any(valid):
            raise ValueError("Persistent hotspot frequency has no valid GHMC pixels.")
        return values.astype(np.float32) / 4.0, valid, {
            "path": str(PERSISTENCE_PATH.relative_to(ROOT)),
            "source_resolution_m": [float(x) for x in source.res],
            "frequency_values": [0, 1, 2, 3, 4],
            "normalization": "frequency / 4",
            "valid_pixels": int(np.count_nonzero(valid)),
        }


def _read_phase5_precision() -> dict[str, float]:
    if not PHASE5_METRICS_PATH.is_file():
        raise FileNotFoundError(f"Phase 5 class metrics are missing: {PHASE5_METRICS_PATH}")
    with PHASE5_METRICS_PATH.open(newline="", encoding="utf-8") as source:
        rows = csv.DictReader(source)
        return {row["Class"]: float(row["Precision"]) for row in rows}


def _ward_geometries(
    ghmc: BaseGeometry,
    crs: rasterio.crs.CRS,
) -> tuple[gpd.GeoDataFrame, dict[str, Any]]:
    wards = gpd.read_file(WARD_BOUNDARY_PATH)
    if wards.empty or wards.crs is None or wards.geometry.isna().any():
        raise ValueError(f"GHMC ward boundaries are empty or have no CRS: {WARD_BOUNDARY_PATH}")
    if "name" not in wards or wards["name"].isna().any() or wards["name"].duplicated().any():
        raise ValueError("GHMC ward boundaries must have unique non-empty `name` attributes.")
    if "id" not in wards:
        raise ValueError("GHMC ward boundary file has no `id` attribute.")
    source_crs = wards.crs.to_string()
    wards = wards.to_crs(crs).copy()
    if (~wards.geometry.is_valid).any() or wards.geometry.is_empty.any():
        raise ValueError("GHMC ward boundaries contain invalid or empty geometries.")
    wards["geometry"] = wards.geometry.intersection(ghmc)
    wards = wards[~wards.geometry.is_empty].copy()
    if wards.empty:
        raise ValueError("No ward geometries intersect the GHMC boundary.")
    ward_union = wards.geometry.union_all()
    sum_area = float(wards.geometry.area.sum())
    overlap_area = sum_area - float(ward_union.area)
    if overlap_area > 1.0:
        raise ValueError(
            f"Clipped ward polygons overlap by {overlap_area:.2f} square metres."
        )
    timestamps = wards.get("@timestamp")
    timestamp_range: dict[str, str] | None = None
    if timestamps is not None:
        parsed = pd.to_datetime(timestamps, errors="coerce", utc=True).dropna()
        if not parsed.empty:
            timestamp_range = {
                "earliest": parsed.min().isoformat(),
                "latest": parsed.max().isoformat(),
            }
    metadata = {
        "path": str(WARD_BOUNDARY_PATH.relative_to(ROOT)),
        "source_crs": source_crs,
        "ward_count": int(len(wards)),
        "ward_coverage_area_km2": float(ward_union.area / 1_000_000.0),
        "ghmc_polygon_area_km2": float(ghmc.area / 1_000_000.0),
        "ward_area_coverage_percent_of_ghmc": float(100.0 * ward_union.area / ghmc.area),
        "ghmc_area_without_ward_polygon_km2": float(ghmc.difference(ward_union).area / 1_000_000.0),
        "overlap_area_m2": max(0.0, overlap_area),
        "source_feature_timestamp_range": timestamp_range,
    }
    return wards, metadata


def _summarize_wards(
    wards: gpd.GeoDataFrame,
    susceptibility_class: np.ndarray,
    susceptibility_score: np.ndarray,
    valid: np.ndarray,
    transform: rasterio.Affine,
) -> tuple[list[dict[str, Any]], list[list[object]], gpd.GeoDataFrame]:
    shapes = [
        (mapping(geometry), index + 1)
        for index, geometry in enumerate(wards.geometry)
        if not geometry.is_empty
    ]
    ward_ids = rasterize(
        shapes,
        out_shape=susceptibility_class.shape,
        transform=transform,
        fill=0,
        dtype="uint16",
        all_touched=False,
    )
    pixel_area = pixel_area_km2(transform)
    records: list[dict[str, Any]] = []
    rows: list[list[object]] = []
    mean_scores: list[float] = []
    for index, ward in wards.reset_index(drop=True).iterrows():
        ward_mask = ward_ids == index + 1
        rasterized_count = int(np.count_nonzero(ward_mask))
        assessed = ward_mask & valid
        pixel_count = int(np.count_nonzero(assessed))
        score_values = susceptibility_score[assessed].astype(np.float64)
        category_counts = {
            class_id: int(np.count_nonzero(susceptibility_class[assessed] == class_id))
            for class_id in SUSCEPTIBILITY_LABELS
        }
        mapped_area = pixel_count * pixel_area
        ward_area = float(ward.geometry.area / 1_000_000.0)
        mean_score = float(score_values.mean()) if pixel_count else None
        mean_scores.append(np.nan if mean_score is None else mean_score)
        record: dict[str, Any] = {
            "ward_id": str(ward["id"]),
            "ward_name": str(ward["name"]),
            "ward_boundary_area_km2": ward_area,
            "rasterized_ward_area_km2": rasterized_count * pixel_area,
            "assessed_area_km2": mapped_area,
            "valid_pixel_count": pixel_count,
            "data_coverage_percent_of_rasterized_ward": (
                100.0 * pixel_count / rasterized_count if rasterized_count else 0.0
            ),
            "coverage_percent_of_ward_polygon_area": (
                100.0 * mapped_area / ward_area if ward_area else 0.0
            ),
            "mean_susceptibility_score": mean_score,
            "median_susceptibility_score": (
                float(np.median(score_values)) if pixel_count else None
            ),
        }
        for class_id, class_name in SUSCEPTIBILITY_LABELS.items():
            area = category_counts[class_id] * pixel_area
            percent = 100.0 * category_counts[class_id] / pixel_count if pixel_count else 0.0
            record[f"{class_name.lower().replace(' ', '_')}_area_km2"] = area
            record[f"{class_name.lower().replace(' ', '_')}_percent"] = percent
        records.append(record)
        rows.append(
            [
                record["ward_id"],
                record["ward_name"],
                f"{ward_area:.6f}",
                f"{record['rasterized_ward_area_km2']:.6f}",
                f"{mapped_area:.6f}",
                pixel_count,
                f"{record['data_coverage_percent_of_rasterized_ward']:.4f}",
                f"{record['coverage_percent_of_ward_polygon_area']:.4f}",
                "" if mean_score is None else f"{mean_score:.6f}",
                "" if not pixel_count else f"{record['median_susceptibility_score']:.6f}",
                *[f"{category_counts[class_id] * pixel_area:.6f}" for class_id in SUSCEPTIBILITY_LABELS],
                *[
                    f"{100 * category_counts[class_id] / pixel_count:.4f}"
                    if pixel_count
                    else "0.0000"
                    for class_id in SUSCEPTIBILITY_LABELS
                ],
            ]
        )

    ward_output = wards.reset_index(drop=True).copy()
    ward_output["mean_susceptibility_score"] = mean_scores
    ward_output["mapped_pixel_count"] = [record["valid_pixel_count"] for record in records]
    return records, rows, ward_output


def _summarize_classes(
    categories: np.ndarray,
    valid: np.ndarray,
    pixel_area: float,
    ghmc_area_km2: float,
) -> tuple[list[dict[str, Any]], list[list[object]]]:
    valid_count = int(np.count_nonzero(valid))
    assessed_area = valid_count * pixel_area
    results: list[dict[str, Any]] = []
    rows: list[list[object]] = []
    for class_id, label in SUSCEPTIBILITY_LABELS.items():
        count = int(np.count_nonzero(valid & (categories == class_id)))
        area = count * pixel_area
        percent_assessed = 100.0 * count / valid_count if valid_count else 0.0
        result = {
            "class_id": class_id,
            "class_name": label,
            "pixel_count": count,
            "area_km2": area,
            "percent_of_assessed_area": percent_assessed,
            "percent_of_ghmc_polygon_area": 100.0 * area / ghmc_area_km2,
        }
        results.append(result)
        rows.append(
            [
                class_id,
                label,
                count,
                f"{area:.6f}",
                f"{percent_assessed:.4f}",
                f"{result['percent_of_ghmc_polygon_area']:.4f}",
            ]
        )
    if not np.isclose(sum(row["area_km2"] for row in results), assessed_area, atol=1e-8):
        raise ValueError("Susceptibility category areas do not sum to the assessed area.")
    return results, rows


def _save_figure(figure: plt.Figure, path: Path, *, overwrite: bool) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing to write through symlink: {path}")
    if path.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {path}; use --overwrite to replace it.")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.stem}.", suffix=".png", dir=path.parent
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        figure.savefig(
            temporary_path,
            format="png",
            dpi=180,
            bbox_inches="tight",
            facecolor="white",
        )
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
        plt.close(figure)


def _decorate_map(
    axis: plt.Axes,
    boundary: gpd.GeoDataFrame,
    *,
    wards: gpd.GeoDataFrame | None = None,
) -> None:
    boundary.boundary.plot(ax=axis, color="#183c3a", linewidth=1.1, zorder=5)
    if wards is not None:
        wards.boundary.plot(ax=axis, color="#536b68", linewidth=0.25, alpha=0.65, zorder=4)
    axis.add_artist(
        AnchoredSizeBar(
            axis.transData,
            5000,
            "5 km",
            "lower right",
            pad=0.35,
            color="#233a3b",
            frameon=True,
            size_vertical=90,
            fontproperties={"size": 8},
        )
    )
    axis.annotate(
        "N",
        xy=(0.96, 0.97),
        xytext=(0.96, 0.90),
        xycoords="axes fraction",
        ha="center",
        va="center",
        fontsize=10,
        weight="bold",
        arrowprops={"arrowstyle": "-|>", "color": "#233a3b", "lw": 1.2},
    )
    axis.set_axis_off()


def _render_maps(
    score_path: Path,
    class_path: Path,
    wards: gpd.GeoDataFrame,
    summary: dict[str, Any],
    *,
    overwrite: bool,
) -> list[Path]:
    output_paths = [
        OUTPUT_DIR / "susceptibility_score_map.png",
        OUTPUT_DIR / "susceptibility_classes_map.png",
        OUTPUT_DIR / "ward_susceptibility_map.png",
    ]
    if not overwrite:
        existing = [path for path in output_paths if path.exists()]
        if existing:
            raise FileExistsError("Susceptibility maps already exist: " + ", ".join(map(str, existing)))
    with rasterio.open(score_path) as dataset:
        scores = dataset.read(1)
        extent = (dataset.bounds.left, dataset.bounds.right, dataset.bounds.bottom, dataset.bounds.top)
        crs = dataset.crs
        score_nodata = dataset.nodata
    with rasterio.open(class_path) as dataset:
        classes = dataset.read(1)
        class_nodata = dataset.nodata
    boundary = gpd.read_file(BOUNDARY_PATH).to_crs(crs)
    score_masked = np.ma.masked_equal(scores, score_nodata)

    figure, axis = plt.subplots(figsize=(9.0, 7.5), constrained_layout=True)
    image = axis.imshow(
        score_masked,
        extent=extent,
        origin="upper",
        cmap="YlOrRd",
        vmin=0.0,
        vmax=1.0,
        interpolation="nearest",
    )
    _decorate_map(axis, boundary)
    figure.colorbar(image, ax=axis, fraction=0.04, pad=0.025, label="Normalized susceptibility score (0–1)")
    figure.suptitle(
        "GHMC urban heat susceptibility | Weighted overlay",
        fontsize=16,
        weight="bold",
        color="#193c3b",
    )
    _save_figure(figure, output_paths[0], overwrite=overwrite)

    class_cmap = ListedColormap([SUSCEPTIBILITY_COLORS[key] for key in SUSCEPTIBILITY_LABELS])
    class_cmap.set_bad((1.0, 1.0, 1.0, 0.0))
    class_norm = BoundaryNorm(np.arange(0.5, 6.0, 1.0), class_cmap.N)
    class_masked = np.ma.masked_equal(classes, class_nodata)
    figure, axis = plt.subplots(figsize=(9.0, 7.5), constrained_layout=True)
    image = axis.imshow(
        class_masked,
        extent=extent,
        origin="upper",
        cmap=class_cmap,
        norm=class_norm,
        interpolation="nearest",
    )
    _decorate_map(axis, boundary, wards=wards)
    colorbar = figure.colorbar(
        image,
        ax=axis,
        ticks=list(SUSCEPTIBILITY_LABELS),
        fraction=0.04,
        pad=0.025,
    )
    colorbar.ax.set_yticklabels([SUSCEPTIBILITY_LABELS[key] for key in SUSCEPTIBILITY_LABELS])
    colorbar.set_label("Weighted susceptibility category")
    figure.suptitle(
        "GHMC heat susceptibility categories | 30 m",
        fontsize=16,
        weight="bold",
        color="#193c3b",
    )
    _save_figure(figure, output_paths[1], overwrite=overwrite)

    figure, axis = plt.subplots(figsize=(10.0, 8.0), constrained_layout=True)
    wards.plot(
        ax=axis,
        column="mean_susceptibility_score",
        cmap="YlOrRd",
        vmin=0.0,
        vmax=1.0,
        edgecolor="#536b68",
        linewidth=0.3,
        legend=True,
        missing_kwds={"color": "#d9ddde", "label": "No valid raster coverage"},
        legend_kwds={"label": "Mean ward susceptibility score (0–1)", "shrink": 0.72},
    )
    _decorate_map(axis, boundary)
    figure.suptitle(
        "Ward-level mean susceptibility | "
        f"{summary['ward_boundaries']['ward_area_coverage_percent_of_ghmc']:.1f}% ward coverage",
        fontsize=16,
        weight="bold",
        color="#193c3b",
    )
    _save_figure(figure, output_paths[2], overwrite=overwrite)
    return output_paths


def _report_text(summary: dict[str, Any]) -> str:
    class_rows = [
        "| Category | Score interval | Area (km²) | % assessed area | % GHMC polygon |",
        "|---|---|---:|---:|---:|",
    ]
    for result in summary["class_area"]:
        lower = CLASS_THRESHOLDS[result["class_id"] - 1]
        upper = CLASS_THRESHOLDS[result["class_id"]]
        interval = f"[{lower:.1f}, {upper:.1f}]" if result["class_id"] == 5 else f"[{lower:.1f}, {upper:.1f})"
        class_rows.append(
            f"| {result['class_name']} | {interval} | {result['area_km2']:.2f} | "
            f"{result['percent_of_assessed_area']:.2f}% | "
            f"{result['percent_of_ghmc_polygon_area']:.2f}% |"
        )
    weight_rows = [
        "| Indicator | Normalized component | Weight | Rationale |",
        "|---|---|---:|---|",
        "| Landsat LST | Mean of four per-scene within-GHMC percentile ranks; requires ≥3 valid dates | 0.35 | Direct thermal evidence receives the largest weight; per-scene ranks reduce over-interpretation of date-to-date absolute differences. |",
        "| NDVI | Inverted robust 2nd–98th percentile scale | 0.20 | Lower vegetation greenness is treated as less cooling potential; Sentinel observation is one date. |",
        "| NDBI | Robust 2nd–98th percentile scale | 0.15 | Higher built-up spectral response is a built-surface indicator; overlaps conceptually with land cover and is therefore not dominant. |",
        "| NDWI | Inverted robust 2nd–98th percentile scale | 0.10 | Lower green–NIR moisture/water response is treated as less cooling potential; this is a spectral proxy, not measured soil moisture. |",
        "| Land cover | Predefined ordinal class scores, 0–1 | 0.10 | Adds interpretable surface context but is down-weighted because Phase 5 bare-land and agricultural precision is weak. |",
        "| Persistent hotspot frequency | Frequency / 4 | 0.10 | Adds repeated-hotspot evidence while avoiding treating four dates as a long-term climatology. |",
    ]
    component_rows = [
        "| Component | Scaling limits / range | Valid pixels after alignment | Mean component score on overlay mask |",
        "|---|---|---:|---:|",
    ]
    for name, metadata in summary["component_statistics"].items():
        if "lower_value" in metadata:
            scale = (
                f"p{metadata['lower_percentile']:.0f}–p{metadata['upper_percentile']:.0f} "
                f"values: {metadata['lower_value']:.5f}–{metadata['upper_value']:.5f}"
            )
        elif name == "lst_percentile":
            scale = "empirical within-scene percentile rank: 0–1"
        elif name == "land_cover":
            scale = "class ordinal mapping: 0–1"
        else:
            scale = "frequency divided by 4: 0–1"
        component_rows.append(
            f"| {name} | {scale} | {metadata['valid_pixels_after_alignment']:,} | "
            f"{metadata['mean_score_on_overlay_mask']:.4f} |"
        )
    return "\n".join(
        [
            "# Phase 7 — Urban heat susceptibility assessment",
            "",
            "## Purpose and interpretation",
            "",
            "This is an exploratory, GIS-based **environmental heat-susceptibility "
            "screening index** for GHMC. It combines remotely sensed surface "
            "temperature, spectral indicators, a predicted land-cover map, and "
            "four-date hotspot frequency. It is **not a human heat-risk prediction "
            "model**, does not predict illness or individual exposure, and is not "
            "ground-truth validated. It is not a forecast or a causal estimate.",
            "",
            "No population, age, health, housing, access to cooling, humidity, "
            "shade-at-person-height, or air-temperature observations are included. "
            "Consequently, the map must not be interpreted as measured human risk "
            "or as a substitute for field or public-health validation.",
            "",
            "## Inputs and common grid",
            "",
            "- Landsat 8/9 Collection 2 Level-2 LST: 2025-04-14, 2025-04-22, "
            "2025-04-30 and 2025-05-08; native 30 m EPSG:32644.",
            "- Sentinel-2 NDVI, NDBI and NDWI: 2025-05-07; source 20 m "
            "EPSG:32644. The indices already include the product baseline "
            "reflectance scaling and QA masking documented in Phase 4.",
            "- Phase 5 land-cover classification: 2025-05-07, source 20 m "
            "EPSG:32644; NoData classes remain excluded.",
            "- Phase 6 hotspot-frequency raster: values 0–4 on the 30 m "
            "Landsat EPSG:32644 grid; NoData remains excluded.",
            "- Analysis grid: native Landsat 30 m; no LST or persistence "
            "resampling. Continuous Sentinel indices use bilinear interpolation "
            "to align 20 m pixels with the 30 m grid; categorical land cover "
            "uses nearest neighbour. These choices preserve continuous versus "
            "categorical semantics; source gaps are not edge-filled.",
            "- Every output pixel requires valid LST percentile information on "
            "at least three of four dates and valid values for all five other "
            "indicators. Pixels outside GHMC or missing any required input are "
            "NoData, not zero susceptibility.",
            "",
            "Sentinel indices and land cover are from 2025-05-07, while Landsat "
            "LST spans 2025-04-14 to 2025-05-08. The composite therefore mixes "
            "dates separated by up to 23 days and assumes these surface indicators "
            "are adequate contextual covariates over that interval.",
            "",
            "## Normalization and weighted overlay",
            "",
            "For each Landsat acquisition, valid GHMC LST values are converted "
            "to empirical percentile ranks within that scene. Pixelwise ranks "
            "are averaged only when at least three dates are valid. This avoids "
            "combining raw temperature levels from different overpasses, but "
            "makes the LST component relative to GHMC and that scene's spatial "
            "distribution; it is not an absolute heat threshold.",
            "",
            "Each Sentinel continuous index is aligned to the Landsat grid, "
            "clipped to the GHMC pixel-centre mask, and linearly scaled between "
            "its valid 2nd and 98th percentiles. Values below/above those limits "
            "are clipped to 0/1 to reduce isolated-extreme influence. NDVI and "
            "NDWI are inverted because higher greenness and green–NIR moisture/"
            "water response are treated as relatively protective; NDBI is not "
            "inverted. Land-cover scores are ordinal design assumptions; hotspot "
            "frequency is divided by four.",
            "",
            "The final score is the weighted sum of six normalized indicators:",
            "",
            "`S = 0.35·LSTrank + 0.20·(1−NDVInorm) + 0.15·NDBInorm + "
            "0.10·(1−NDWInorm) + 0.10·LandCoverScore + 0.10·(HotspotCount/4)`",
            "",
            "Weights sum to 1.0. They are transparent expert-informed starting "
            "weights, not weights fitted to independent observations or elicited "
            "through a validated stakeholder process. NDBI, land cover, and LST "
            "are not statistically independent; the weights reduce but do not "
            "remove potential double-counting.",
            "",
            *weight_rows,
            "",
            "### Land-cover ordinal score assumptions",
            "",
            "| Phase 5 class | Score | Interpretation |",
            "|---|---:|---|",
            "| Built-up | 1.00 | Highest relative surface susceptibility assumption. |",
            "| Vegetation | 0.20 | Lower relative susceptibility due to potential shade/evapotranspiration; no canopy structure is measured. |",
            "| Water | 0.00 | Lowest surface susceptibility assumption; this does not represent nearby population exposure. |",
            "| Bare land | 0.80 | High relative susceptibility assumption for exposed, dry surfaces. |",
            "| Agricultural land | 0.40 | Intermediate assumption; crop cover and moisture vary and are not directly measured. |",
            "",
            "The Phase 5 assessment reported bare-land precision "
            f"{summary['phase5_precision'].get('Bare land', float('nan')):.4f} and "
            "agricultural-land precision "
            f"{summary['phase5_precision'].get('Agricultural land', float('nan')):.4f}. "
            "Land cover has only 0.10 overlay weight; its ordinal scores and "
            "resulting contribution remain uncertain. Phase 5 metrics are "
            "agreement with a spatial holdout of ESA WorldCover 2021, not "
            "independent contemporary ground truth.",
            "",
            "## Susceptibility categories and area",
            "",
            "The score is bounded to [0, 1]. Equal-width score intervals create "
            "five transparent categories; these are index bins, not calibrated "
            "hazard or health thresholds.",
            "",
            "| Category | Score interval |",
            "|---|---|",
            "| Very Low | [0.0, 0.2) |",
            "| Low | [0.2, 0.4) |",
            "| Moderate | [0.4, 0.6) |",
            "| High | [0.6, 0.8) |",
            "| Very High | [0.8, 1.0] |",
            "",
            f"Valid overlay area is {summary['valid_area_km2']:.2f} km² "
            f"({summary['valid_percent_of_ghmc_pixel_centers']:.2f}% of GHMC "
            f"pixel centres); {summary['valid_percent_of_ghmc_polygon_area']:.2f}% "
            "of projected GHMC polygon area is represented by valid 30 m pixels. "
            "Area uses the projected pixel determinant (0.0009 km²/pixel).",
            "",
            *class_rows,
            "",
            "Percent of assessed area uses only valid overlay pixels. The separate "
            "GHMC-polygon percentage uses the full projected GHMC area as its "
            "denominator, so category percentages need not sum to 100% in that "
            "column. Raster pixel-centre inclusion creates small boundary-area "
            "differences.",
            "",
            "### Component scaling summary",
            "",
            *component_rows,
            "",
            "The overall score distribution on the assessed mask has mean "
            f"{summary['score_statistics']['mean']:.4f}, median "
            f"{summary['score_statistics']['median']:.4f}, and 5th–95th "
            f"percentiles {summary['score_statistics']['p05']:.4f}–"
            f"{summary['score_statistics']['p95']:.4f}.",
            "",
            "## Ward-level summaries and boundary coverage",
            "",
            f"The existing GHMC ward file contains {summary['ward_boundaries']['ward_count']} "
            "valid, non-overlapping ward polygons in EPSG:4326. After clipping "
            "to GHMC, their union covers "
            f"{summary['ward_boundaries']['ward_coverage_area_km2']:.2f} km², "
            f"or {summary['ward_boundaries']['ward_area_coverage_percent_of_ghmc']:.2f}% "
            "of GHMC; approximately "
            f"{summary['ward_boundaries']['ghmc_area_without_ward_polygon_km2']:.2f} "
            "km² has no ward polygon in this input. The source feature timestamps "
            f"range from {summary['ward_boundaries']['source_feature_timestamp_range']['earliest']} "
            f"to {summary['ward_boundaries']['source_feature_timestamp_range']['latest']}. "
            "Ward summaries and the choropleth cover only existing ward polygons; "
            "missing ward coverage is not assigned or imputed.",
            "",
            "The CSV reports per ward: boundary and rasterized areas, valid "
            "assessed area, raster coverage, mean/median score, and area and "
            "percent in every susceptibility category. Ward category percentages "
            "use valid overlay pixels within that ward as the denominator.",
            "",
            "## Maps and outputs",
            "",
            "- `susceptibility_score_map.png`: continuous 0–1 score for GHMC.",
            "- `susceptibility_classes_map.png`: five categories with ward outlines.",
            "- `ward_susceptibility_map.png`: mean score by available ward polygon.",
            "- `susceptibility_score.tif`: one-band float32 score, NoData −9999.",
            "- `susceptibility_class.tif`: one-band uint8 class codes 1–5, NoData 255.",
            "- `susceptibility_components.tif`: six normalized indicator bands.",
            "- `susceptibility_area_summary.csv`, `ward_susceptibility_summary.csv`, "
            "and `susceptibility_summary.json`: class, ward, scaling, and QC metrics.",
            "",
            "All rasters use EPSG:32644 and the native 30 m Landsat grid. Source "
            "archives and all Phase 1–6 outputs are preserved.",
            "",
            "## Limitations and validation status",
            "",
            "- This weighted overlay is not ground-truth validated. No independent "
            "surface-temperature or susceptibility labels were supplied.",
            "- The weights, percentile scaling and land-cover ordinal values are "
            "design assumptions. Alternative weights or percentile limits can "
            "change rankings and class areas; no sensitivity/robustness study is "
            "implied by this single configuration.",
            "- Four Landsat observations span only 24 days and are snapshots, not "
            "a climatology or long-term trend. The persistence frequency is based "
            "on these four dates only.",
            "- LST is land-surface temperature, not air temperature. The score "
            "does not represent human exposure, vulnerability, or health risk.",
            "- Sentinel indices and land cover are from one May 7 acquisition and "
            "the overlay includes inputs from dates up to 23 days apart.",
            "- NDVI, NDBI, NDWI, LST and predicted land cover can be correlated or "
            "redundant. A linear weighted sum does not account for interactions.",
            "- Phase 5 weak bare-land/agricultural precision, WorldCover's four-year "
            "label offset, and the 2017–2018-era incomplete ward coverage limit "
            "interpretation.",
            "",
            "Automated checks verified score recomputation from normalized "
            "components and weights, category thresholds, EPSG:32644/30 m "
            "georeferencing, NoData masks, area totals, ward row counts, and "
            "visualization integrity. These are implementation/output checks, "
            "not scientific ground-truth validation.",
            "",
        ]
    )


def _write_maps_and_report(
    score_path: Path,
    class_path: Path,
    ward_map: gpd.GeoDataFrame,
    summary: dict[str, Any],
    *,
    overwrite: bool,
) -> list[Path]:
    maps = _render_maps(score_path, class_path, ward_map, summary, overwrite=overwrite)
    write_text(REPORT_PATH, _report_text(summary), overwrite=overwrite)
    return maps


def validate_outputs(summary: dict[str, Any]) -> dict[str, int | float]:
    score_path = OUTPUT_DIR / "susceptibility_score.tif"
    class_path = OUTPUT_DIR / "susceptibility_class.tif"
    components_path = OUTPUT_DIR / "susceptibility_components.tif"
    scenes = discover_scenes()
    with rasterio.open(scenes[0].lst_path) as reference:
        geometry = load_projected_boundary(reference.crs)
        inside = geometry_mask(
            [geometry],
            out_shape=reference.shape,
            transform=reference.transform,
            invert=True,
            all_touched=False,
        )
        expected_grid = (reference.crs, reference.transform, reference.shape, reference.res)

    for path, nodata, descriptions in (
        (score_path, FLOAT_NODATA, ("heat_susceptibility_score",)),
        (class_path, CLASS_NODATA, ("susceptibility_category",)),
        (
            components_path,
            FLOAT_NODATA,
            tuple(INDEX_WEIGHTS),
        ),
    ):
        if not path.is_file():
            raise FileNotFoundError(f"Missing Phase 7 raster: {path}")
        with rasterio.open(path) as dataset:
            actual_grid = (dataset.crs, dataset.transform, dataset.shape, dataset.res)
            if actual_grid != expected_grid or dataset.nodata != nodata:
                raise ValueError(f"Unexpected georeferencing or NoData in {path}.")
            if dataset.descriptions != descriptions:
                raise ValueError(f"Unexpected band descriptions in {path}.")
            values = dataset.read()
        if path == score_path:
            score = values[0]
        elif path == class_path:
            classes = values[0]
        else:
            components = values

    valid = np.isfinite(score) & (score != FLOAT_NODATA)
    if np.any(valid & ~inside):
        raise ValueError("Susceptibility score contains values outside the GHMC boundary.")
    if not np.array_equal(classes == CLASS_NODATA, ~valid):
        raise ValueError("Susceptibility score/class NoData masks do not match.")
    if not np.all(components[:, ~valid] == FLOAT_NODATA):
        raise ValueError("Normalized component raster NoData mask does not match the score.")
    if np.any(~np.isfinite(components[:, valid])) or np.any(
        (components[:, valid] < 0.0) | (components[:, valid] > 1.0)
    ):
        raise ValueError("Normalized component values must be finite and in [0, 1].")
    if not np.all(np.isfinite(score[valid])) or np.any((score[valid] < 0) | (score[valid] > 1)):
        raise ValueError("Valid susceptibility scores must be finite and in [0, 1].")
    expected_score = weighted_overlay(
        components,
        valid,
    )
    if not np.allclose(score[valid], expected_score[valid], atol=2e-6):
        raise ValueError("Score raster does not reproduce from component bands and weights.")
    expected_classes = classify_susceptibility(score, valid)
    if not np.array_equal(classes, expected_classes):
        raise ValueError("Susceptibility class codes do not match score thresholds.")

    area = pixel_area_km2(expected_grid[1])
    if not np.isclose(
        sum(item["area_km2"] for item in summary["class_area"]),
        np.count_nonzero(valid) * area,
        atol=1e-8,
    ):
        raise ValueError("Susceptibility class areas do not sum to valid raster area.")
    area_csv = OUTPUT_DIR / "susceptibility_area_summary.csv"
    with area_csv.open(newline="", encoding="utf-8") as source:
        area_rows = list(csv.DictReader(source))
    if len(area_rows) != len(SUSCEPTIBILITY_LABELS):
        raise ValueError("Susceptibility area CSV does not contain all five categories.")
    for row, expected in zip(area_rows, summary["class_area"], strict=True):
        if (
            int(row["class_id"]) != expected["class_id"]
            or row["susceptibility_class"] != expected["class_name"]
            or not np.isclose(float(row["area_km2"]), expected["area_km2"], atol=1e-6)
        ):
            raise ValueError("Susceptibility area CSV differs from computed class areas.")
    ward_csv = OUTPUT_DIR / "ward_susceptibility_summary.csv"
    with ward_csv.open(newline="", encoding="utf-8") as source:
        ward_rows = list(csv.DictReader(source))
    if len(ward_rows) != summary["ward_boundaries"]["ward_count"]:
        raise ValueError("Ward summary row count differs from the ward boundary count.")
    if len({row["ward_id"] for row in ward_rows}) != len(ward_rows):
        raise ValueError("Ward summary contains duplicate IDs.")
    if len({row["ward_name"] for row in ward_rows}) != len(ward_rows):
        raise ValueError("Ward summary contains duplicate names.")
    for row in ward_rows:
        if int(row["valid_pixel_count"]) > 0:
            category_percentages = [
                float(row[f"{label} percent"]) for label in SUSCEPTIBILITY_LABELS.values()
            ]
            if not np.isclose(sum(category_percentages), 100.0, atol=0.01):
                raise ValueError(f"Ward category percentages do not sum to 100: {row['ward_name']}")

    map_paths = (
        OUTPUT_DIR / "susceptibility_score_map.png",
        OUTPUT_DIR / "susceptibility_classes_map.png",
        OUTPUT_DIR / "ward_susceptibility_map.png",
    )
    from PIL import Image

    for path in map_paths:
        if not path.is_file():
            raise FileNotFoundError(f"Missing Phase 7 map: {path}")
        with Image.open(path) as image:
            if image.format != "PNG" or image.width < 800 or image.height < 500:
                raise ValueError(f"Invalid or unexpectedly small map: {path}")
            image.verify()
    if not REPORT_PATH.is_file():
        raise FileNotFoundError(f"Missing Phase 7 report: {REPORT_PATH}")
    report = REPORT_PATH.read_text(encoding="utf-8").lower()
    for caveat in (
        "not a human heat-risk prediction model",
        "not ground-truth validated",
        "not air temperature",
        "ward",
    ):
        if caveat not in report:
            raise ValueError(f"Susceptibility report omits required caveat: {caveat}")
    return {
        "valid_pixels": int(np.count_nonzero(valid)),
        "georeferenced_rasters": 3,
        "maps": len(map_paths),
        "ward_rows": len(ward_rows),
        "valid_area_km2": float(np.count_nonzero(valid) * area),
    }


def run(*, overwrite: bool = False) -> dict[str, Any]:
    output_paths = [
        OUTPUT_DIR / "susceptibility_score.tif",
        OUTPUT_DIR / "susceptibility_class.tif",
        OUTPUT_DIR / "susceptibility_components.tif",
        OUTPUT_DIR / "susceptibility_area_summary.csv",
        OUTPUT_DIR / "ward_susceptibility_summary.csv",
        OUTPUT_DIR / "susceptibility_summary.json",
        OUTPUT_DIR / "susceptibility_score_map.png",
        OUTPUT_DIR / "susceptibility_classes_map.png",
        OUTPUT_DIR / "ward_susceptibility_map.png",
        REPORT_PATH,
    ]
    if not overwrite:
        existing = [path for path in output_paths if path.exists()]
        if existing:
            raise FileExistsError(
                "Phase 7 outputs already exist: "
                + ", ".join(str(path) for path in existing)
                + "; use --overwrite to replace Phase 7 products only."
            )

    scenes = discover_scenes()
    with rasterio.open(scenes[0].lst_path) as reference:
        if reference.crs is None or reference.crs != EXPECTED_CRS or reference.res != (30.0, 30.0):
            raise ValueError("Reference Landsat grid must be EPSG:32644 at 30 m.")
        geometry = load_projected_boundary(reference.crs)
        inside = geometry_mask(
            [geometry],
            out_shape=reference.shape,
            transform=reference.transform,
            invert=True,
            all_touched=False,
        )
        scene_ranks: list[np.ndarray] = []
        scene_validity: list[np.ndarray] = []
        lst_scene_metadata: list[dict[str, Any]] = []
        for scene in scenes:
            with rasterio.open(scene.lst_path) as dataset:
                if (
                    dataset.crs != reference.crs
                    or dataset.transform != reference.transform
                    or dataset.shape != reference.shape
                ):
                    raise ValueError(f"LST grid differs from reference for {scene.date}.")
                values = dataset.read(1).astype(np.float32, copy=False)
                valid = _valid_mask(values, dataset.nodata) & inside
                if not np.any(valid):
                    raise ValueError(f"No valid GHMC LST pixels for {scene.date}.")
                scene_ranks.append(percentile_rank(values, valid))
                scene_validity.append(valid)
                lst_scene_metadata.append(
                    {
                        "date": scene.date,
                        "path": str(scene.lst_path.relative_to(ROOT)),
                        "valid_pixels": int(np.count_nonzero(valid)),
                        "valid_mean_c": float(values[valid].mean()),
                        "valid_min_c": float(values[valid].min()),
                        "valid_max_c": float(values[valid].max()),
                    }
                )
        rank_stack = np.stack(scene_ranks)
        lst_valid_count = np.count_nonzero(np.stack(scene_validity), axis=0)
        lst_valid = inside & (lst_valid_count >= MIN_VALID_LST_DATES)
        rank_sum = np.nansum(rank_stack, axis=0)
        lst_percentile = np.full(reference.shape, np.nan, dtype=np.float32)
        lst_percentile[lst_valid] = (
            rank_sum[lst_valid] / lst_valid_count[lst_valid]
        ).astype(np.float32)
        grid_metadata = {
            "crs": reference.crs.to_string(),
            "transform": tuple(reference.transform),
            "width": reference.width,
            "height": reference.height,
            "resolution_m": [float(value) for value in reference.res],
            "ghmc_pixel_centers": int(np.count_nonzero(inside)),
            "pixel_area_km2": pixel_area_km2(reference.transform),
        }
        reference_crs = reference.crs
        reference_transform = reference.transform
        reference_shape = reference.shape

    components: dict[str, np.ndarray] = {"lst_percentile": lst_percentile}
    component_validity: dict[str, np.ndarray] = {"lst_percentile": lst_valid}
    component_metadata: dict[str, dict[str, Any]] = {
        "lst_percentile": {
            "path": [item["path"] for item in lst_scene_metadata],
            "acquisition_dates": [item["date"] for item in lst_scene_metadata],
            "normalization": "per-scene empirical percentile rank; mean of valid ranks",
            "minimum_valid_dates": MIN_VALID_LST_DATES,
            "valid_pixels_after_alignment": int(np.count_nonzero(lst_valid)),
        }
    }
    for index_name, risk_name, invert in (
        ("NDVI", "low_ndvi", True),
        ("NDBI", "ndbi", False),
        ("NDWI", "low_ndwi", True),
    ):
        with rasterio.open(scenes[0].lst_path) as reference:
            aligned, valid, source_metadata = _read_reprojected_index(
                index_name,
                reference,
                inside,
            )
        normalized, scale_metadata = robust_normalize(
            aligned,
            valid,
            invert=invert,
        )
        components[risk_name] = normalized
        component_validity[risk_name] = valid
        component_metadata[risk_name] = {**source_metadata, **scale_metadata}

    with rasterio.open(scenes[0].lst_path) as reference:
        land_cover_score, land_cover_valid, land_cover_metadata = _read_land_cover(
            reference,
            inside,
        )
        hotspot_frequency, frequency_valid, frequency_metadata = _read_persistence(
            reference,
            inside,
        )
    components["land_cover"] = land_cover_score
    component_validity["land_cover"] = land_cover_valid
    component_metadata["land_cover"] = land_cover_metadata
    components["hotspot_frequency"] = hotspot_frequency
    component_validity["hotspot_frequency"] = frequency_valid
    component_metadata["hotspot_frequency"] = frequency_metadata

    component_names = tuple(INDEX_WEIGHTS)
    joint_valid = inside.copy()
    for name in component_names:
        joint_valid &= component_validity[name] & np.isfinite(components[name])
    valid_pixels = int(np.count_nonzero(joint_valid))
    if valid_pixels == 0:
        raise ValueError("No GHMC pixels have all required valid susceptibility indicators.")
    component_stack = np.stack([components[name] for name in component_names])
    score = weighted_overlay(component_stack, joint_valid)
    classes = classify_susceptibility(score, joint_valid)
    components_output = np.full(component_stack.shape, FLOAT_NODATA, dtype=np.float32)
    components_output[:, joint_valid] = component_stack[:, joint_valid]
    score_output = np.full(reference_shape, FLOAT_NODATA, dtype=np.float32)
    score_output[joint_valid] = score[joint_valid]
    class_output = np.full(reference_shape, CLASS_NODATA, dtype=np.uint8)
    class_output[joint_valid] = classes[joint_valid]
    ghmc_area_km2 = float(geometry.area / 1_000_000.0)
    pixel_area = grid_metadata["pixel_area_km2"]
    valid_area = valid_pixels * pixel_area
    class_area, class_rows = _summarize_classes(
        class_output,
        joint_valid,
        pixel_area,
        ghmc_area_km2,
    )
    score_values = score[joint_valid].astype(np.float64)
    for name in component_names:
        aligned_valid = component_validity[name]
        component_metadata[name]["mean_score_on_overlay_mask"] = float(
            components[name][joint_valid].mean()
        )
        component_metadata[name]["valid_pixels_after_alignment"] = int(
            np.count_nonzero(aligned_valid)
        )

    wards, ward_metadata = _ward_geometries(geometry, reference_crs)
    ward_records, ward_rows, ward_map = _summarize_wards(
        wards,
        class_output,
        score_output,
        joint_valid,
        reference_transform,
    )
    ward_headers = [
        "ward_id",
        "ward_name",
        "ward_boundary_area_km2",
        "rasterized_ward_area_km2",
        "assessed_area_km2",
        "valid_pixel_count",
        "data_coverage_percent_of_rasterized_ward",
        "coverage_percent_of_ward_polygon_area",
        "mean_susceptibility_score",
        "median_susceptibility_score",
        *[f"{name} area km2" for name in SUSCEPTIBILITY_LABELS.values()],
        *[f"{name} percent" for name in SUSCEPTIBILITY_LABELS.values()],
    ]
    precision = _read_phase5_precision()
    component_statistics: dict[str, dict[str, Any]] = {}
    for name in component_names:
        values = components[name][joint_valid].astype(np.float64)
        metadata = component_metadata[name]
        component_statistics[name] = {
            **metadata,
            "mean_score_on_overlay_mask": float(values.mean()),
            "min_score_on_overlay_mask": float(values.min()),
            "max_score_on_overlay_mask": float(values.max()),
        }
    summary: dict[str, Any] = {
        "generated_utc": datetime.now().astimezone().isoformat(),
        "study_area": "Greater Hyderabad Municipal Corporation, Telangana, India",
        "interpretation": "exploratory environmental surface heat susceptibility; not a human heat-risk prediction model",
        "ground_truth_validation": False,
        "analysis_grid": grid_metadata,
        "ghmc_polygon_area_km2": ghmc_area_km2,
        "valid_pixels": valid_pixels,
        "valid_area_km2": valid_area,
        "valid_percent_of_ghmc_pixel_centers": (
            100.0 * valid_pixels / grid_metadata["ghmc_pixel_centers"]
        ),
        "valid_percent_of_ghmc_polygon_area": 100.0 * valid_area / ghmc_area_km2,
        "score_statistics": {
            "min": float(score_values.min()),
            "max": float(score_values.max()),
            "mean": float(score_values.mean()),
            "median": float(np.median(score_values)),
            "p05": float(np.quantile(score_values, 0.05)),
            "p95": float(np.quantile(score_values, 0.95)),
        },
        "class_area": class_area,
        "class_thresholds": {
            str(class_id): {
                "label": label,
                "lower_inclusive": CLASS_THRESHOLDS[class_id - 1],
                "upper": CLASS_THRESHOLDS[class_id],
                "upper_inclusive": class_id == 5,
            }
            for class_id, label in SUSCEPTIBILITY_LABELS.items()
        },
        "weights": INDEX_WEIGHTS,
        "land_cover_scores": component_metadata["land_cover"]["class_scores"],
        "normalization": {
            "continuous_sentinel_indices": (
                f"percentile min-max from p{PERCENTILE_LOW:g} to p{PERCENTILE_HIGH:g}, "
                "clipped to [0,1]"
            ),
            "lst": (
                f"mean of per-scene within-GHMC empirical percentile ranks; "
                f"requires at least {MIN_VALID_LST_DATES} of {len(scenes)} dates"
            ),
            "hotspot_frequency": "count / 4",
            "land_cover": "ordinal score by predicted class",
        },
        "landsat_scenes": lst_scene_metadata,
        "component_statistics": component_statistics,
        "sentinel_indices": {
            name: component_metadata[risk_name]
            for name, risk_name in (("NDVI", "low_ndvi"), ("NDBI", "ndbi"), ("NDWI", "low_ndwi"))
        },
        "persistent_hotspot_frequency": frequency_metadata,
        "phase5_precision": precision,
        "ward_boundaries": ward_metadata,
        "ward_summary_count": len(ward_records),
        "output_paths": {
            "score_raster": "data/processed/heat_susceptibility/susceptibility_score.tif",
            "class_raster": "data/processed/heat_susceptibility/susceptibility_class.tif",
            "components_raster": "data/processed/heat_susceptibility/susceptibility_components.tif",
            "class_area_csv": "data/processed/heat_susceptibility/susceptibility_area_summary.csv",
            "ward_summary_csv": "data/processed/heat_susceptibility/ward_susceptibility_summary.csv",
        },
    }

    tags = {
        "study_area": "GHMC, Hyderabad, Telangana, India",
        "crs": "EPSG:32644",
        "resolution": "30 m",
        "method": "exploratory normalized weighted overlay",
        "weights": json.dumps(INDEX_WEIGHTS, sort_keys=True),
        "normalization": summary["normalization"]["continuous_sentinel_indices"],
        "no_data_policy": "outside GHMC or any required indicator invalid remains NoData",
        "not_ground_truth_validated": "true",
        "not_human_heat_risk_prediction": "true",
    }
    score_path = OUTPUT_DIR / "susceptibility_score.tif"
    class_path = OUTPUT_DIR / "susceptibility_class.tif"
    components_path = OUTPUT_DIR / "susceptibility_components.tif"
    write_raster(
        score_path,
        score_output,
        crs=reference_crs,
        transform=reference_transform,
        nodata=FLOAT_NODATA,
        descriptions=("heat_susceptibility_score",),
        tags=tags,
        overwrite=overwrite,
    )
    write_raster(
        class_path,
        class_output,
        crs=reference_crs,
        transform=reference_transform,
        nodata=CLASS_NODATA,
        descriptions=("susceptibility_category",),
        tags={
            **tags,
            "class_codes": "; ".join(
                f"{class_id}={label}" for class_id, label in SUSCEPTIBILITY_LABELS.items()
            ),
            "class_breaks": "[0,.2), [.2,.4), [.4,.6), [.6,.8), [.8,1]",
        },
        overwrite=overwrite,
    )
    write_raster(
        components_path,
        components_output,
        crs=reference_crs,
        transform=reference_transform,
        nodata=FLOAT_NODATA,
        descriptions=component_names,
        tags={
            **tags,
            "component_weights": json.dumps(INDEX_WEIGHTS, sort_keys=True),
        },
        overwrite=overwrite,
    )
    write_csv(
        OUTPUT_DIR / "susceptibility_area_summary.csv",
        [
            "class_id",
            "susceptibility_class",
            "pixel_count",
            "area_km2",
            "percent_of_assessed_area",
            "percent_of_ghmc_polygon_area",
        ],
        class_rows,
        overwrite=overwrite,
    )
    write_csv(
        OUTPUT_DIR / "ward_susceptibility_summary.csv",
        ward_headers,
        ward_rows,
        overwrite=overwrite,
    )
    write_json(
        OUTPUT_DIR / "susceptibility_summary.json",
        summary,
        overwrite=overwrite,
    )
    maps = _write_maps_and_report(
        score_path,
        class_path,
        ward_map,
        summary,
        overwrite=overwrite,
    )
    validation = validate_outputs(summary)
    print(
        f"Phase 7 validation passed: {valid_pixels:,} classified pixels "
        f"({valid_area:.2f} km2), {len(class_area)} categories, "
        f"{len(ward_records)} ward summaries, {len(maps)} maps."
    )
    summary["validation"] = validation
    write_json(
        OUTPUT_DIR / "susceptibility_summary.json",
        summary,
        overwrite=True,
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace Phase 7 outputs only; Phase 1–6 products are never modified.",
    )
    args = parser.parse_args()
    run(overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
