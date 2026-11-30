"""Calculate scene-relative heat anomalies, intensity classes, and persistence."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import rasterio

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.analysis.urban_heat_common import (
    CLASS_NODATA,
    FLOAT_NODATA,
    HOTSPOT_THRESHOLD_Z,
    INTENSITY_LABELS,
    OUTPUT_DIR,
    PERSISTENT_HOTSPOT_MIN_DATES,
    PERSISTENT_HOTSPOT_TOTAL_DATES,
    boundary_mask,
    classify_z_scores,
    discover_scenes,
    load_projected_boundary,
    persistence_from_masks,
    pixel_area_km2,
    write_csv,
    write_json,
    write_raster,
)

SCENE_STATS_PATH = OUTPUT_DIR / "scene_statistics.json"
HOTSPOT_AREAS_PATH = OUTPUT_DIR / "hotspot_areas.csv"


def prepare(*, overwrite: bool = False) -> dict[str, Any]:
    scenes = discover_scenes()
    expected_outputs = [
        SCENE_STATS_PATH,
        HOTSPOT_AREAS_PATH,
        OUTPUT_DIR / "hotspot_persistence_frequency.tif",
        OUTPUT_DIR / "persistent_hotspots_3_of_4.tif",
    ]
    for scene in scenes:
        expected_outputs.extend(
            (
                OUTPUT_DIR / f"lst_anomaly_{scene.date}.tif",
                OUTPUT_DIR / f"heat_intensity_{scene.date}.tif",
                OUTPUT_DIR / f"hotspots_{scene.date}.tif",
            )
        )
    if not overwrite:
        existing = [path for path in expected_outputs if path.exists()]
        if existing:
            raise FileExistsError(
                "Urban heat outputs already exist: "
                + ", ".join(str(path) for path in existing)
                + "; rerun with --overwrite to replace Phase 6 outputs."
            )

    with rasterio.open(scenes[0].lst_path) as reference:
        if reference.crs is None:
            raise ValueError("Landsat LST raster has no CRS.")
        reference_crs = reference.crs
        reference_transform = reference.transform
        reference_shape = (reference.height, reference.width)
        geometry = load_projected_boundary(reference_crs)
        inside = boundary_mask(geometry, reference_shape, reference_transform)
        ghmc_pixels = int(np.count_nonzero(inside))
        area_per_pixel = pixel_area_km2(reference_transform)
        grid = {
            "crs": reference.crs.to_string(),
            "transform": tuple(reference.transform),
            "width": reference.width,
            "height": reference.height,
            "resolution_m": [float(value) for value in reference.res],
            "ghmc_pixel_centers": ghmc_pixels,
            "pixel_area_km2": area_per_pixel,
        }

    scene_validity: list[np.ndarray] = []
    scene_hotspots: list[np.ndarray] = []
    results: list[dict[str, Any]] = []
    area_rows: list[list[object]] = []

    for scene in scenes:
        with rasterio.open(scene.lst_path) as dataset:
            if dataset.crs != reference_crs or dataset.transform != reference_transform:
                raise ValueError(f"Unexpected LST grid change for {scene.date}.")
            values = dataset.read(1).astype(np.float32, copy=False)
            nodata = dataset.nodata
            valid = np.isfinite(values)
            if nodata is not None:
                valid &= values != nodata
            if np.any(valid & ~inside):
                raise ValueError(
                    f"{scene.date}: source LST contains valid pixels outside GHMC."
                )
            valid &= inside
            valid_values = values[valid].astype(np.float64)
            if valid_values.size == 0:
                raise ValueError(f"{scene.date}: no valid GHMC LST pixels.")
            mean_c = float(valid_values.mean())
            std_c = float(valid_values.std(ddof=0))
            if not np.isfinite(std_c) or std_c <= 0:
                raise ValueError(f"{scene.date}: scene standard deviation is invalid.")

            anomaly = np.full(values.shape, FLOAT_NODATA, dtype=np.float32)
            z_scores = np.full(values.shape, FLOAT_NODATA, dtype=np.float32)
            anomaly[valid] = values[valid] - mean_c
            z_scores[valid] = anomaly[valid] / std_c
            intensity = classify_z_scores(z_scores, valid)
            hotspot = np.full(values.shape, CLASS_NODATA, dtype=np.uint8)
            hotspot[valid] = 0
            hotspot[valid & (z_scores >= HOTSPOT_THRESHOLD_Z)] = 1

            anomaly_path = OUTPUT_DIR / f"lst_anomaly_{scene.date}.tif"
            intensity_path = OUTPUT_DIR / f"heat_intensity_{scene.date}.tif"
            hotspot_path = OUTPUT_DIR / f"hotspots_{scene.date}.tif"
            common_tags = {
                "acquisition_date": scene.date,
                "source_lst": str(scene.lst_path.relative_to(ROOT)),
                "method": "scene-relative population z-score over valid GHMC pixel centres",
                "scene_mean_c": f"{mean_c:.8f}",
                "scene_std_c": f"{std_c:.8f}",
                "hotspot_threshold_z": str(HOTSPOT_THRESHOLD_Z),
                "crs": "EPSG:32644",
                "resolution": "30 m",
                "outside_ghmc_and_source_nodata": "preserved as NoData",
            }
            write_raster(
                anomaly_path,
                np.stack((anomaly, z_scores)),
                crs=dataset.crs,
                transform=dataset.transform,
                nodata=FLOAT_NODATA,
                descriptions=("LST_anomaly_C", "scene_z_score"),
                tags=common_tags,
                overwrite=overwrite,
            )
            write_raster(
                intensity_path,
                intensity,
                crs=dataset.crs,
                transform=dataset.transform,
                nodata=CLASS_NODATA,
                descriptions=("heat_intensity_class",),
                tags={
                    **common_tags,
                    "class_definitions": "; ".join(
                        f"{class_id}: {label}"
                        for class_id, label in INTENSITY_LABELS.items()
                    ),
                },
                overwrite=overwrite,
            )
            write_raster(
                hotspot_path,
                hotspot,
                crs=dataset.crs,
                transform=dataset.transform,
                nodata=CLASS_NODATA,
                descriptions=("hotspot_binary",),
                tags={
                    **common_tags,
                    "values": "0 not hotspot; 1 hotspot; 255 NoData",
                },
                overwrite=overwrite,
            )

        valid_count = int(np.count_nonzero(valid))
        class_counts = {
            str(class_id): int(np.count_nonzero(intensity == class_id))
            for class_id in INTENSITY_LABELS
        }
        hotspot_count = int(np.count_nonzero(hotspot == 1))
        scene_stats = {
            "date": scene.date,
            "scene_prefix": scene.prefix,
            "lst_source": str(scene.lst_path.relative_to(ROOT)),
            "reflectance_source": str(scene.reflectance_path.relative_to(ROOT)),
            "valid_pixels": valid_count,
            "valid_percent_of_ghmc_pixel_centers": 100.0 * valid_count / ghmc_pixels,
            "masked_or_invalid_percent_of_ghmc_pixel_centers": (
                100.0 * (ghmc_pixels - valid_count) / ghmc_pixels
            ),
            "min_c": float(valid_values.min()),
            "max_c": float(valid_values.max()),
            "mean_c": mean_c,
            "median_c": float(np.median(valid_values)),
            "std_c_population": std_c,
            "p05_c": float(np.quantile(valid_values, 0.05)),
            "p25_c": float(np.quantile(valid_values, 0.25)),
            "p75_c": float(np.quantile(valid_values, 0.75)),
            "p95_c": float(np.quantile(valid_values, 0.95)),
            "hotspot_threshold_c": mean_c + HOTSPOT_THRESHOLD_Z * std_c,
            "hotspot_threshold_z": HOTSPOT_THRESHOLD_Z,
            "hotspot_pixels": hotspot_count,
            "hotspot_area_km2": hotspot_count * area_per_pixel,
            "hotspot_percent_of_valid_pixels": 100.0 * hotspot_count / valid_count,
            "hotspot_percent_of_ghmc_polygon_area": (
                100.0 * hotspot_count * area_per_pixel / geometry.area * 1_000_000.0
            ),
            "intensity_class_pixels": class_counts,
            "outputs": {
                "anomaly": str(anomaly_path.relative_to(ROOT)),
                "intensity": str(intensity_path.relative_to(ROOT)),
                "hotspot": str(hotspot_path.relative_to(ROOT)),
            },
        }
        results.append(scene_stats)
        area_rows.append(
            [
                scene.date,
                valid_count,
                hotspot_count,
                f"{hotspot_count * area_per_pixel:.4f}",
                f"{scene_stats['hotspot_percent_of_valid_pixels']:.4f}",
                f"{scene_stats['hotspot_percent_of_ghmc_polygon_area']:.4f}",
                f"{mean_c:.4f}",
                f"{std_c:.4f}",
                f"{scene_stats['hotspot_threshold_c']:.4f}",
            ]
        )
        scene_validity.append(valid)
        scene_hotspots.append(hotspot == 1)

    hotspot_stack = np.stack(scene_hotspots)
    validity_stack = np.stack(scene_validity)
    frequency, persistent, common_valid = persistence_from_masks(
        hotspot_stack,
        validity_stack,
        minimum_dates=PERSISTENT_HOTSPOT_MIN_DATES,
    )
    common_count = int(np.count_nonzero(common_valid))
    persistent_count = int(np.count_nonzero(persistent == 1))
    with rasterio.open(scenes[0].lst_path) as reference:
        persistence_tags = {
            "dates": ", ".join(scene.date for scene in scenes),
            "definition": (
                "hotspot in at least 3 of 4 acquisitions, on the same 30 m grid; "
                "only pixels valid on all four dates are assessed"
            ),
            "hotspot_threshold": "scene-relative z-score >= 1.0",
            "crs": "EPSG:32644",
            "resolution": "30 m",
            "nodata": str(CLASS_NODATA),
        }
        write_raster(
            OUTPUT_DIR / "hotspot_persistence_frequency.tif",
            frequency,
            crs=reference.crs,
            transform=reference.transform,
            nodata=CLASS_NODATA,
            descriptions=("hotspot_observation_count_0_to_4",),
            tags=persistence_tags,
            overwrite=overwrite,
        )
        write_raster(
            OUTPUT_DIR / "persistent_hotspots_3_of_4.tif",
            persistent,
            crs=reference.crs,
            transform=reference.transform,
            nodata=CLASS_NODATA,
            descriptions=("persistent_hotspot_flag",),
            tags={
                **persistence_tags,
                "values": "0 fewer than 3 hotspot observations; 1 hotspot in >=3 of 4 dates",
            },
            overwrite=overwrite,
        )

    persistence_summary = {
        "valid_all_four_dates_pixels": common_count,
        "valid_all_four_dates_area_km2": common_count * area_per_pixel,
        "persistent_hotspot_pixels": persistent_count,
        "persistent_hotspot_area_km2": persistent_count * area_per_pixel,
        "persistent_percent_of_common_valid_pixels": (
            100.0 * persistent_count / common_count if common_count else 0.0
        ),
        "persistent_percent_of_ghmc_polygon_area": (
            100.0 * persistent_count * area_per_pixel / geometry.area * 1_000_000.0
        ),
        "minimum_hot_observations": PERSISTENT_HOTSPOT_MIN_DATES,
        "total_observations": PERSISTENT_HOTSPOT_TOTAL_DATES,
    }
    payload: dict[str, Any] = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "study_area": "GHMC, Hyderabad, Telangana, India",
        "grid": grid,
        "observation_dates": [scene.date for scene in scenes],
        "date_window_days": (
            datetime.strptime(scenes[-1].date, "%Y-%m-%d").date()
            - datetime.strptime(scenes[0].date, "%Y-%m-%d").date()
        ).days,
        "method": {
            "anomaly_c": "LST - scene mean over valid GHMC pixel centres",
            "z_score": "(LST - scene mean) / population standard deviation",
            "hotspot_threshold_z": HOTSPOT_THRESHOLD_Z,
            "intensity_classes": {
                str(key): value for key, value in INTENSITY_LABELS.items()
            },
            "persistent_hotspot": (
                "hot in at least 3 of 4 dates and valid on all four dates"
            ),
        },
        "scenes": results,
        "persistence": persistence_summary,
        "outputs": {
            "persistence_frequency": "data/processed/urban_heat/hotspot_persistence_frequency.tif",
            "persistent_hotspots": "data/processed/urban_heat/persistent_hotspots_3_of_4.tif",
            "scene_statistics": str(SCENE_STATS_PATH.relative_to(ROOT)),
            "hotspot_areas": str(HOTSPOT_AREAS_PATH.relative_to(ROOT)),
        },
    }
    write_json(SCENE_STATS_PATH, payload, overwrite=overwrite)
    write_csv(
        HOTSPOT_AREAS_PATH,
        [
            "Acquisition date",
            "Valid pixels",
            "Hotspot pixels (z >= 1)",
            "Hotspot area km2",
            "Percent of valid pixels",
            "Percent of GHMC polygon area",
            "Mean LST C",
            "Population std C",
            "Hotspot threshold C",
        ],
        area_rows,
        overwrite=overwrite,
    )
    print(
        f"Prepared four scenes: {sum(item['hotspot_pixels'] for item in results):,} "
        f"scene hotspot pixels; {persistent_count:,} pixels persist in >=3/4 "
        "observations."
    )
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    prepare(overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
