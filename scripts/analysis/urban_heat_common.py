"""Shared paths, raster checks, statistical helpers, and output writers."""

from __future__ import annotations

import csv
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.features import geometry_mask
from rasterio.transform import Affine
from shapely.geometry.base import BaseGeometry


ROOT = Path(__file__).resolve().parents[2]
LST_DIR = ROOT / "data/processed/landsat/lst"
REFLECTANCE_DIR = ROOT / "data/processed/landsat/surface_reflectance"
LAND_COVER_RASTER = ROOT / "data/processed/land_cover/land_cover_2025-05-07.tif"
BOUNDARY_PATH = ROOT / "data/raw/boundaries/ghmc-area.geojson"
OUTPUT_DIR = ROOT / "data/processed/urban_heat"
VISUALIZATION_DIR = ROOT / "data/processed/visualizations"
REPORT_PATH = ROOT / "docs/URBAN_HEAT_ANALYSIS.md"
EXPECTED_CRS = CRS.from_epsg(32644)
FLOAT_NODATA = -9999.0
CLASS_NODATA = 255
HOTSPOT_THRESHOLD_Z = 1.0
PERSISTENT_HOTSPOT_MIN_DATES = 3
PERSISTENT_HOTSPOT_TOTAL_DATES = 4
INTENSITY_LABELS = {
    1: "Below scene mean (z < 0)",
    2: "Near scene mean (0 <= z < 1)",
    3: "Hotspot (1 <= z < 1.5)",
    4: "High hotspot (1.5 <= z < 2)",
    5: "Extreme hotspot (z >= 2)",
}
INTENSITY_COLORS = {
    1: "#3d82b7",
    2: "#a9c5d8",
    3: "#f4d35e",
    4: "#ee964b",
    5: "#c44536",
}
LAND_COVER_NAMES = {
    1: "Built-up",
    2: "Vegetation",
    3: "Water",
    4: "Bare land",
    5: "Agricultural land",
}
INDEX_FORMULAS = {
    "NDVI": ("SR_B5", "SR_B4", "(SR_B5 - SR_B4) / (SR_B5 + SR_B4)"),
    "NDBI": ("SR_B6", "SR_B5", "(SR_B6 - SR_B5) / (SR_B6 + SR_B5)"),
    "NDWI": ("SR_B3", "SR_B5", "(SR_B3 - SR_B5) / (SR_B3 + SR_B5)"),
}


@dataclass(frozen=True)
class LandsatScene:
    date: str
    prefix: str
    lst_path: Path
    reflectance_path: Path


def discover_scenes() -> list[LandsatScene]:
    lst_paths = sorted(LST_DIR.glob("*_LST_C.tif"))
    if len(lst_paths) != 4:
        raise FileNotFoundError(
            f"Expected exactly four Landsat LST rasters in {LST_DIR}, found {len(lst_paths)}."
        )
    scenes: list[LandsatScene] = []
    for lst_path in lst_paths:
        prefix = lst_path.name.removesuffix("_LST_C.tif")
        date_match = re.search(r"_(20\d{6})_", prefix)
        if date_match is None:
            raise ValueError(f"Cannot determine Landsat acquisition date from {lst_path.name}")
        date = datetime.strptime(date_match.group(1), "%Y%m%d").date().isoformat()
        reflectance_path = REFLECTANCE_DIR / f"{prefix}_surface_reflectance.tif"
        if not reflectance_path.is_file():
            raise FileNotFoundError(
                f"Matching Landsat surface-reflectance raster is missing: {reflectance_path}"
            )
        scenes.append(
            LandsatScene(
                date=date,
                prefix=prefix,
                lst_path=lst_path,
                reflectance_path=reflectance_path,
            )
        )
    if len({scene.date for scene in scenes}) != 4:
        raise ValueError("Landsat acquisition dates must be unique.")
    scenes.sort(key=lambda scene: scene.date)

    reference_metadata: tuple[CRS | None, Affine, int, int, tuple[float, float]] | None = None
    for scene in scenes:
        with rasterio.open(scene.lst_path) as lst, rasterio.open(
            scene.reflectance_path
        ) as reflectance:
            if lst.count != 1 or lst.descriptions[0] != "LST_Celsius":
                raise ValueError(f"Unexpected LST band metadata: {scene.lst_path}")
            if lst.crs != EXPECTED_CRS or lst.res != (30.0, 30.0):
                raise ValueError(
                    f"Expected native EPSG:32644 30 m LST raster: {scene.lst_path}"
                )
            if reflectance.count != 5 or reflectance.descriptions != (
                "SR_B2",
                "SR_B3",
                "SR_B4",
                "SR_B5",
                "SR_B6",
            ):
                raise ValueError(f"Unexpected Landsat reflectance bands: {scene.reflectance_path}")
            if (
                reflectance.crs != lst.crs
                or reflectance.transform != lst.transform
                or reflectance.width != lst.width
                or reflectance.height != lst.height
                or reflectance.res != lst.res
            ):
                raise ValueError(
                    f"LST and reflectance grids are not aligned for {scene.date}."
                )
            metadata = (lst.crs, lst.transform, lst.width, lst.height, lst.res)
            if reference_metadata is None:
                reference_metadata = metadata
            elif metadata != reference_metadata:
                raise ValueError(
                    "Landsat scenes do not share an identical grid; "
                    "pixelwise temporal comparison is not safe without an explicit grid strategy."
                )
    return scenes


def load_projected_boundary(crs: CRS = EXPECTED_CRS) -> BaseGeometry:
    boundary = gpd.read_file(BOUNDARY_PATH)
    if boundary.empty or boundary.geometry.isna().all():
        raise ValueError(f"GHMC boundary has no usable geometry: {BOUNDARY_PATH}")
    if boundary.crs is None:
        boundary = boundary.set_crs("EPSG:4326")
    geometry = boundary.to_crs(crs).geometry.union_all()
    if geometry.is_empty or not geometry.is_valid:
        raise ValueError("GHMC boundary is empty or invalid after projection.")
    return geometry


def boundary_mask(
    geometry: BaseGeometry,
    shape: tuple[int, int],
    transform: Affine,
) -> np.ndarray:
    inside = geometry_mask(
        [geometry],
        out_shape=shape,
        transform=transform,
        invert=True,
        all_touched=False,
    )
    if not inside.any():
        raise ValueError("The reference raster grid has no pixel centres inside GHMC.")
    return inside


def classify_z_scores(
    z_scores: np.ndarray,
    valid: np.ndarray,
) -> np.ndarray:
    if z_scores.shape != valid.shape:
        raise ValueError("Z-score and validity arrays must have the same shape.")
    result = np.full(z_scores.shape, CLASS_NODATA, dtype=np.uint8)
    usable = valid & np.isfinite(z_scores)
    result[usable] = 1
    result[usable & (z_scores >= 0.0)] = 2
    result[usable & (z_scores >= 1.0)] = 3
    result[usable & (z_scores >= 1.5)] = 4
    result[usable & (z_scores >= 2.0)] = 5
    return result


def persistence_from_masks(
    hotspot_masks: np.ndarray,
    valid_masks: np.ndarray,
    *,
    minimum_dates: int = PERSISTENT_HOTSPOT_MIN_DATES,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if hotspot_masks.shape != valid_masks.shape or hotspot_masks.ndim != 3:
        raise ValueError("Hotspot and validity masks must be matching 3D arrays.")
    if not 1 <= minimum_dates <= hotspot_masks.shape[0]:
        raise ValueError("Minimum persistence dates must be within the observation count.")
    common_valid = np.all(valid_masks, axis=0)
    frequency = np.full(common_valid.shape, CLASS_NODATA, dtype=np.uint8)
    persistent = np.full(common_valid.shape, CLASS_NODATA, dtype=np.uint8)
    counts = np.count_nonzero(hotspot_masks & valid_masks, axis=0).astype(np.uint8)
    frequency[common_valid] = counts[common_valid]
    persistent[common_valid] = (counts[common_valid] >= minimum_dates).astype(np.uint8)
    return frequency, persistent, common_valid


def pixel_area_km2(transform: Affine) -> float:
    area_m2 = abs(transform.a * transform.e - transform.b * transform.d)
    if not np.isfinite(area_m2) or area_m2 <= 0:
        raise ValueError(f"Invalid raster pixel area from transform {transform}.")
    return float(area_m2 / 1_000_000.0)


def pearson_correlation(
    first: np.ndarray, second: np.ndarray, valid: np.ndarray
) -> tuple[float, int]:
    if first.shape != second.shape or first.shape != valid.shape:
        raise ValueError("Correlation inputs and validity mask must have matching shapes.")
    mask = valid & np.isfinite(first) & np.isfinite(second)
    count = int(np.count_nonzero(mask))
    if count < 2:
        raise ValueError(f"Pearson correlation requires at least two valid pairs; found {count}.")
    x = first[mask].astype(np.float64, copy=False)
    y = second[mask].astype(np.float64, copy=False)
    if np.std(x) == 0.0 or np.std(y) == 0.0:
        raise ValueError("Pearson correlation is undefined for a constant input.")
    return float(np.corrcoef(x, y)[0, 1]), count


def write_raster(
    path: Path,
    values: np.ndarray,
    *,
    crs: CRS,
    transform: Affine,
    nodata: int | float,
    descriptions: tuple[str, ...],
    tags: dict[str, str],
    overwrite: bool = False,
) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing to write through symlink: {path}")
    if path.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {path}; use --overwrite to replace it.")
    if values.ndim == 2:
        values = values[np.newaxis, :, :]
    if values.ndim != 3 or values.shape[0] != len(descriptions):
        raise ValueError(f"Unexpected raster shape for {path}: {values.shape}")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.stem}.", suffix=".tif", dir=path.parent
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    dtype = np.dtype(values.dtype)
    profile: dict[str, Any] = {
        "driver": "GTiff",
        "width": int(values.shape[2]),
        "height": int(values.shape[1]),
        "count": int(values.shape[0]),
        "dtype": dtype.name,
        "crs": crs,
        "transform": transform,
        "nodata": nodata,
        "compress": "DEFLATE",
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }
    if np.issubdtype(dtype, np.floating):
        profile["predictor"] = 3
    elif np.issubdtype(dtype, np.integer):
        profile["predictor"] = 2
    try:
        with rasterio.open(temporary_path, mode="w", **profile) as output:
            output.write(values)
            for index, name in enumerate(descriptions, start=1):
                output.set_band_description(index, name)
            output.update_tags(**tags)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def write_json(path: Path, payload: dict[str, Any], *, overwrite: bool = False) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing to write through symlink: {path}")
    if path.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {path}; use --overwrite to replace it.")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, text=True
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(payload, output, indent=2, allow_nan=False)
            output.write("\n")
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def write_csv(
    path: Path,
    header: list[str],
    rows: list[list[object]],
    *,
    overwrite: bool = False,
) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing to write through symlink: {path}")
    if path.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {path}; use --overwrite to replace it.")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, text=True
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", newline="", encoding="utf-8") as output:
            writer = csv.writer(output)
            writer.writerow(header)
            writer.writerows(rows)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def write_text(path: Path, text: str, *, overwrite: bool = False) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing to write through symlink: {path}")
    if path.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {path}; use --overwrite to replace it.")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, text=True
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(text)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
