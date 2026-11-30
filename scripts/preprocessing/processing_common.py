"""Shared raster, boundary, output, and quality-report helpers."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.errors import WindowError
from rasterio.features import geometry_mask, geometry_window
from rasterio.windows import Window
from shapely.geometry import mapping
from shapely.geometry.base import BaseGeometry


OUTPUT_NODATA = -9999.0
GHMC_CRS = CRS.from_epsg(32644)


class PreprocessingError(ValueError):
    """Raised when source data cannot be processed without guessing."""


def load_ghmc_boundary(path: Path) -> gpd.GeoDataFrame:
    boundary = gpd.read_file(path)
    if boundary.empty or boundary.geometry.isna().all():
        raise PreprocessingError(f"GHMC boundary has no geometries: {path}")
    if boundary.crs is None:
        # RFC 7946 GeoJSON without a CRS member uses WGS 84 longitude/latitude.
        boundary = boundary.set_crs("EPSG:4326")
    geometry = boundary.geometry.union_all()
    if geometry.is_empty or not geometry.is_valid:
        raise PreprocessingError(f"GHMC boundary is empty or geometrically invalid: {path}")
    return boundary


def project_ghmc_boundary(
    boundary: gpd.GeoDataFrame, raster_crs: CRS | None
) -> BaseGeometry:
    if raster_crs is None:
        raise PreprocessingError("Source raster has no CRS.")
    if raster_crs != GHMC_CRS:
        raise PreprocessingError(
            f"Expected source CRS {GHMC_CRS}, found {raster_crs}; "
            "reprojection of source imagery is not enabled."
        )
    geometry = boundary.to_crs(raster_crs).geometry.union_all()
    if geometry.is_empty or not geometry.is_valid:
        raise PreprocessingError("Reprojected GHMC boundary is empty or invalid.")
    return geometry


def assert_same_grid(
    reference: rasterio.io.DatasetReader,
    candidate: rasterio.io.DatasetReader,
    candidate_name: str,
) -> None:
    if (
        candidate.crs != reference.crs
        or candidate.transform != reference.transform
        or candidate.width != reference.width
        or candidate.height != reference.height
    ):
        raise PreprocessingError(
            f"{candidate_name} is not aligned with reference raster "
            f"{reference.name}; no implicit reprojection is performed."
        )


def clipped_window_and_mask(
    reference: rasterio.io.DatasetReader, geometry: BaseGeometry
) -> tuple[Window, np.ndarray]:
    try:
        window = geometry_window(reference, [mapping(geometry)])
    except WindowError as exc:
        raise PreprocessingError(
            f"GHMC geometry does not overlap raster {reference.name}"
        ) from exc
    window = window.round_offsets(op="floor").round_lengths(op="ceil")
    height, width = int(window.height), int(window.width)
    if height <= 0 or width <= 0:
        raise PreprocessingError(f"GHMC crop has no pixels in {reference.name}")
    inside = geometry_mask(
        [mapping(geometry)],
        out_shape=(height, width),
        transform=reference.window_transform(window),
        invert=True,
        all_touched=False,
    )
    if not inside.any():
        raise PreprocessingError(f"GHMC crop contains no pixel centers in {reference.name}")
    return window, inside


def read_band_window(
    dataset: rasterio.io.DatasetReader, window: Window
) -> tuple[np.ndarray, np.ndarray]:
    values = dataset.read(1, window=window)
    valid = dataset.read_masks(1, window=window) > 0
    nodata = dataset.nodata
    if nodata is not None:
        if np.isnan(nodata):
            valid &= np.isfinite(values)
        else:
            valid &= values != nodata
    return values, valid


def classify_quality(
    inside: np.ndarray,
    source_valid: np.ndarray,
    cloud_flag: np.ndarray,
    saturation_flag: np.ndarray,
    other_qa_flag: np.ndarray,
) -> tuple[dict[str, np.ndarray], np.ndarray]:
    nodata = inside & ~source_valid
    cloud = inside & source_valid & cloud_flag
    saturated = inside & source_valid & ~cloud_flag & saturation_flag
    other = (
        inside
        & source_valid
        & ~cloud_flag
        & ~saturation_flag
        & other_qa_flag
    )
    valid = (
        inside
        & source_valid
        & ~cloud_flag
        & ~saturation_flag
        & ~other_qa_flag
    )
    return {
        "nodata": nodata,
        "cloud": cloud,
        "saturated": saturated,
        "other_qa": other,
        "valid": valid,
    }, valid


def quality_record(
    *,
    product: str,
    source: str,
    output_path: Path,
    root: Path,
    reference: rasterio.io.DatasetReader,
    window: Window,
    inside: np.ndarray,
    categories: dict[str, np.ndarray],
) -> dict[str, Any]:
    aoi_pixels = int(np.count_nonzero(inside))
    if aoi_pixels == 0:
        raise PreprocessingError(f"No GHMC pixels available for {output_path}")
    counts = {
        name: int(np.count_nonzero(mask))
        for name, mask in categories.items()
    }
    if sum(counts.values()) != aoi_pixels:
        raise PreprocessingError(
            f"Quality categories do not partition GHMC pixels for {output_path}"
        )
    percentages = {
        name: round(100.0 * count / aoi_pixels, 4)
        for name, count in counts.items()
    }
    return {
        "product": product,
        "source": source,
        "output": str(output_path.relative_to(root)),
        "crs": reference.crs.to_string(),
        "width": int(window.width),
        "height": int(window.height),
        "resolution": [float(value) for value in reference.res],
        "aoi_pixels": aoi_pixels,
        "valid_pixels": counts["valid"],
        "valid_percent": percentages["valid"],
        "cloud_masked_pixels": counts["cloud"],
        "cloud_masked_percent": percentages["cloud"],
        "nodata_pixels": counts["nodata"],
        "nodata_percent": percentages["nodata"],
        "saturated_pixels": counts["saturated"],
        "saturated_percent": percentages["saturated"],
        "other_qa_masked_pixels": counts["other_qa"],
        "other_qa_masked_percent": percentages["other_qa"],
    }


def write_float_raster(
    *,
    output_path: Path,
    values: np.ndarray,
    crs: CRS,
    transform: rasterio.Affine,
    band_names: tuple[str, ...],
    tags: dict[str, str],
    overwrite: bool,
) -> None:
    if output_path.is_symlink():
        raise OSError(f"Refusing to write through symlink: {output_path}")
    if output_path.exists() and not overwrite:
        raise FileExistsError(
            f"Output already exists: {output_path}; rerun with --overwrite to replace it"
        )
    if values.ndim == 2:
        values = values[np.newaxis, :, :]
    if values.ndim != 3 or values.shape[0] != len(band_names):
        raise PreprocessingError(f"Unexpected output array shape for {output_path}: {values.shape}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{output_path.stem}.",
        suffix=".tif",
        dir=output_path.parent,
    )
    os.close(file_descriptor)
    temporary_path = Path(temporary_name)
    profile = {
        "driver": "GTiff",
        "width": int(values.shape[2]),
        "height": int(values.shape[1]),
        "count": int(values.shape[0]),
        "dtype": "float32",
        "crs": crs,
        "transform": transform,
        "nodata": OUTPUT_NODATA,
        "compress": "DEFLATE",
        "predictor": 3,
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }
    try:
        with rasterio.open(temporary_path, mode="w", **profile) as destination:
            destination.write(values.astype(np.float32, copy=False))
            for index, name in enumerate(band_names, start=1):
                destination.set_band_description(index, name)
            destination.update_tags(**tags)
        os.replace(temporary_path, output_path)
    finally:
        temporary_path.unlink(missing_ok=True)
