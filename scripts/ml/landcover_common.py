"""Shared configuration and raster helpers for land-cover classification."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.transform import Affine


ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = ROOT / "data/processed/land_cover"
FEATURE_RASTER = OUTPUT_DIR / "features_20m.tif"
REFERENCE_RASTER = OUTPUT_DIR / "worldcover_2021_labels_20m.tif"
SPLIT_RASTER = OUTPUT_DIR / "spatial_split_20m.tif"
MODEL_PATH = OUTPUT_DIR / "random_forest.joblib"
MODEL_METADATA_PATH = OUTPUT_DIR / "model_metadata.json"
PREDICTION_RASTER = OUTPUT_DIR / "land_cover_2025-05-07.tif"
WORLD_COVER_RASTER = (
    ROOT
    / "data/raw/reference/esa_worldcover/"
    / "ESA_WorldCover_10m_2021_v200_N15E078_Map.tif"
)
WORLD_COVER_URL = (
    "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
    "ESA_WorldCover_10m_2021_v200_N15E078_Map.tif"
)

FEATURE_NAMES = (
    "B02_reflectance",
    "B03_reflectance",
    "B04_reflectance",
    "B08_reflectance",
    "B11_reflectance",
    "NDVI",
    "NDBI",
    "NDWI",
)
CLASS_IDS = (1, 2, 3, 4, 5)
CLASS_NAMES = {
    1: "Built-up",
    2: "Vegetation",
    3: "Water",
    4: "Bare land",
    5: "Agricultural land",
}
CLASS_COLORS = {
    1: "#d95f59",
    2: "#2a9d67",
    3: "#3d8fd1",
    4: "#c5a36a",
    5: "#e5c84b",
}
WORLDCOVER_CLASS_CODES = {
    1: (50,),
    2: (10, 20, 30, 90, 95, 100),
    3: (80,),
    4: (60,),
    5: (40,),
}
NODATA_FLOAT = -9999.0
CLASS_NODATA = 0
EXPECTED_CRS = CRS.from_epsg(32644)


def reclassify_worldcover(values: np.ndarray) -> np.ndarray:
    """Map ESA WorldCover source codes to the five project classes."""
    result = np.zeros(values.shape, dtype=np.uint8)
    for class_id, source_codes in WORLDCOVER_CLASS_CODES.items():
        result[np.isin(values, source_codes)] = class_id
    return result


def spatial_block_ids(
    transform: Affine,
    rows: np.ndarray,
    cols: np.ndarray,
    block_size_m: int,
) -> np.ndarray:
    """Return a common integer group id for each pixel's projected spatial block."""
    if block_size_m <= 0:
        raise ValueError("Spatial block size must be a positive number of metres.")
    x = transform.c + transform.a * (cols + 0.5) + transform.b * (rows + 0.5)
    y = transform.f + transform.d * (cols + 0.5) + transform.e * (rows + 0.5)
    block_coordinates = np.column_stack(
        (
            np.floor(x / block_size_m).astype(np.int64),
            np.floor(y / block_size_m).astype(np.int64),
        )
    )
    return np.unique(block_coordinates, axis=0, return_inverse=True)[1].astype(
        np.int32
    )


def assert_same_grid(
    reference: rasterio.io.DatasetReader,
    candidate: rasterio.io.DatasetReader,
) -> None:
    if (
        candidate.crs != reference.crs
        or candidate.transform != reference.transform
        or candidate.width != reference.width
        or candidate.height != reference.height
    ):
        raise ValueError(
            f"Raster grid mismatch: {candidate.name} versus {reference.name}"
        )


def write_raster_atomic(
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
        raise FileExistsError(f"Output already exists: {path}")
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


def write_text_atomic(
    path: Path, text: str, *, overwrite: bool = False
) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing to write through symlink: {path}")
    if path.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {path}")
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
