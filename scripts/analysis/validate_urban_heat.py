"""Verify Phase 6 raster math, NoData masks, metadata, tables, and map files."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.analysis.urban_heat_common import (  # noqa: E402
    CLASS_NODATA,
    FLOAT_NODATA,
    OUTPUT_DIR,
    REPORT_PATH,
    VISUALIZATION_DIR,
    boundary_mask,
    classify_z_scores,
    discover_scenes,
    load_projected_boundary,
    persistence_from_masks,
    pixel_area_km2,
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate() -> dict[str, Any]:
    scenes = discover_scenes()
    stats_path = OUTPUT_DIR / "scene_statistics.json"
    analysis_path = OUTPUT_DIR / "analysis_metrics.json"
    _require(stats_path.is_file(), f"Missing scene statistics: {stats_path}")
    _require(analysis_path.is_file(), f"Missing analysis metrics: {analysis_path}")
    scene_summary = json.loads(stats_path.read_text(encoding="utf-8"))
    metrics = json.loads(analysis_path.read_text(encoding="utf-8"))
    _require(
        scene_summary["observation_dates"] == [scene.date for scene in scenes],
        "Scene statistics are not in chronological acquisition-date order.",
    )

    scene_validity: list[np.ndarray] = []
    scene_hotspots: list[np.ndarray] = []
    verified_rasters = 0
    with rasterio.open(scenes[0].lst_path) as reference:
        _require(reference.crs is not None, "Reference LST has no CRS.")
        geometry = load_projected_boundary(reference.crs)
        inside = boundary_mask(
            geometry,
            (reference.height, reference.width),
            reference.transform,
        )
        area_per_pixel = pixel_area_km2(reference.transform)
        for scene, summary in zip(scenes, scene_summary["scenes"], strict=True):
            _require(scene.date == summary["date"], "Scene statistics are out of order.")
            with rasterio.open(scene.lst_path) as lst_dataset:
                _require(
                    lst_dataset.crs == reference.crs
                    and lst_dataset.transform == reference.transform
                    and lst_dataset.shape == reference.shape
                    and lst_dataset.res == (30.0, 30.0),
                    f"Unexpected source LST grid for {scene.date}.",
                )
                lst = lst_dataset.read(1).astype(np.float32, copy=False)
                valid = np.isfinite(lst)
                if lst_dataset.nodata is not None:
                    valid &= lst != lst_dataset.nodata
                _require(
                    not np.any(valid & ~inside),
                    f"{scene.date}: source LST contains valid pixels outside GHMC.",
                )
                valid &= inside
                values = lst[valid].astype(np.float64)
                _require(values.size > 0, f"{scene.date}: no valid LST values.")
                mean = float(values.mean())
                standard_deviation = float(values.std(ddof=0))
                anomaly_expected = np.full(lst.shape, FLOAT_NODATA, dtype=np.float32)
                z_expected = np.full(lst.shape, FLOAT_NODATA, dtype=np.float32)
                anomaly_expected[valid] = lst[valid] - mean
                z_expected[valid] = anomaly_expected[valid] / standard_deviation
                intensity_expected = classify_z_scores(z_expected, valid)
                hotspot_expected = np.full(lst.shape, CLASS_NODATA, dtype=np.uint8)
                hotspot_expected[valid] = (z_expected[valid] >= 1.0).astype(np.uint8)

            _require(summary["valid_pixels"] == int(np.count_nonzero(valid)), "Valid-pixel count mismatch.")
            _require(
                abs(summary["mean_c"] - mean) < 1e-6
                and abs(summary["std_c_population"] - standard_deviation) < 1e-6,
                f"{scene.date}: reported scene statistics do not match source pixels.",
            )
            products = (
                (
                    OUTPUT_DIR / f"lst_anomaly_{scene.date}.tif",
                    ("LST_anomaly_C", "scene_z_score"),
                    FLOAT_NODATA,
                ),
                (
                    OUTPUT_DIR / f"heat_intensity_{scene.date}.tif",
                    ("heat_intensity_class",),
                    CLASS_NODATA,
                ),
                (
                    OUTPUT_DIR / f"hotspots_{scene.date}.tif",
                    ("hotspot_binary",),
                    CLASS_NODATA,
                ),
            )
            for path, descriptions, nodata in products:
                _require(path.is_file(), f"Missing phase 6 raster: {path}")
                with rasterio.open(path) as output:
                    _require(
                        output.crs == reference.crs
                        and output.transform == reference.transform
                        and output.shape == reference.shape
                        and output.res == (30.0, 30.0)
                        and output.nodata == nodata
                        and output.descriptions == descriptions,
                        f"Unexpected georeferencing or band metadata in {path}.",
                    )
                    data = output.read()
                if path.name.startswith("lst_anomaly_"):
                    _require(
                        np.array_equal(data[0] == FLOAT_NODATA, ~valid)
                        and np.array_equal(data[1] == FLOAT_NODATA, ~valid)
                        and np.allclose(data[0, valid], anomaly_expected[valid], atol=2e-4)
                        and np.allclose(data[1, valid], z_expected[valid], atol=2e-5),
                        f"{scene.date}: anomaly or z-score values/NoData are incorrect.",
                    )
                elif path.name.startswith("heat_intensity_"):
                    _require(
                        np.array_equal(data[0], intensity_expected),
                        f"{scene.date}: intensity classes do not match z-score thresholds.",
                    )
                else:
                    _require(
                        np.array_equal(data[0], hotspot_expected),
                        f"{scene.date}: binary hotspots do not match z >= 1.0.",
                    )
                    scene_hotspots.append(data[0] == 1)
                verified_rasters += 1
            scene_validity.append(valid)
            _require(
                abs(
                    summary["hotspot_area_km2"]
                    - summary["hotspot_pixels"] * area_per_pixel
                )
                < 1e-8,
                f"{scene.date}: hotspot area calculation is incorrect.",
            )

    frequency_expected, persistent_expected, common_valid = persistence_from_masks(
        np.stack(scene_hotspots),
        np.stack(scene_validity),
    )
    persistence_products = (
        (
            OUTPUT_DIR / "hotspot_persistence_frequency.tif",
            frequency_expected,
            "hotspot_observation_count_0_to_4",
        ),
        (
            OUTPUT_DIR / "persistent_hotspots_3_of_4.tif",
            persistent_expected,
            "persistent_hotspot_flag",
        ),
    )
    for path, expected, description in persistence_products:
        _require(path.is_file(), f"Missing persistence raster: {path}")
        with rasterio.open(path) as output:
            _require(
                output.crs == reference.crs
                and output.transform == reference.transform
                and output.shape == reference.shape
                and output.res == (30.0, 30.0)
                and output.nodata == CLASS_NODATA
                and output.descriptions == (description,),
                f"Unexpected persistence raster metadata in {path}.",
            )
            _require(
                np.array_equal(output.read(1), expected),
                f"Persistence values do not match all-date common-valid hotspot logic: {path}.",
            )
        verified_rasters += 1

    _require(
        len(metrics["lst_index_correlations"]) == len(scenes) * 3,
        "Expected three same-date Landsat index correlations for each scene.",
    )
    _require(
        all(
            -1.0 <= item["pearson_r"] <= 1.0 and item["sample_count"] > 1
            for item in metrics["lst_index_correlations"]
        ),
        "Correlation coefficients or sample counts are invalid.",
    )
    _require(
        len(metrics["lst_by_land_cover"]) == len(scenes) * 5,
        "Expected one LST distribution per scene and each of five land-cover classes.",
    )
    _require(
        len(metrics["hotspot_pairwise_comparison"]) == 6,
        "Expected all six pairwise comparisons of four dates.",
    )
    _require(
        np.all((frequency_expected[common_valid] >= 0) & (frequency_expected[common_valid] <= 4)),
        "Persistence frequency is outside the 0–4 range.",
    )

    visualization_paths = [
        *(
            VISUALIZATION_DIR / f"heat_intensity_{scene.date}.png"
            for scene in scenes
        ),
        VISUALIZATION_DIR / "urban_heat_overview.png",
        VISUALIZATION_DIR / "persistent_hotspots.png",
        VISUALIZATION_DIR / "lst_index_correlations.png",
        VISUALIZATION_DIR / "lst_landcover_distributions.png",
    ]
    for path in visualization_paths:
        _require(path.is_file(), f"Missing urban heat visualization: {path}")
        with Image.open(path) as image:
            _require(
                image.format == "PNG" and image.width >= 800 and image.height >= 400,
                f"Invalid or unexpectedly small visualization: {path}",
            )
            image.verify()
    _require(REPORT_PATH.is_file(), f"Missing detailed report: {REPORT_PATH}")
    report_text = REPORT_PATH.read_text(encoding="utf-8")
    for required_phrase in (
        "not atmospheric or near-surface air temperature",
        "long-term",
        "correlation does not",
        "bare-land",
    ):
        _require(required_phrase in report_text.lower(), f"Report omits limitation: {required_phrase}")

    return {
        "scenes_validated": len(scenes),
        "georeferenced_rasters_validated": verified_rasters,
        "visualizations_validated": len(visualization_paths),
        "common_valid_pixels": int(np.count_nonzero(common_valid)),
        "persistent_hotspot_pixels": int(np.count_nonzero(persistent_expected == 1)),
        "report": str(REPORT_PATH.relative_to(ROOT)),
    }


def main() -> int:
    result = validate()
    print(
        f"Phase 6 validation passed: {result['scenes_validated']} scenes, "
        f"{result['georeferenced_rasters_validated']} georeferenced rasters, "
        f"{result['visualizations_validated']} visualizations."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
