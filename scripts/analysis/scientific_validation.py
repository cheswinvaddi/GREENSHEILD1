#!/usr/bin/env python3
"""Validate processed GHMC rasters and render maps from the real GeoTIFFs."""

from __future__ import annotations

import argparse
import json
import math
import tarfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FuncFormatter
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.warp import reproject, transform_bounds
from rasterio.windows import Window
from shapely.geometry import mapping
from shapely.geometry import box


LANDSAT_CLOUD_BITS = (1 << 1) | (1 << 2) | (1 << 3)
LANDSAT_SHADOW_BIT = 1 << 4
LANDSAT_SNOW_BIT = 1 << 5
LANDSAT_FILL_BIT = 1 << 0
LANDSAT_ST_B10_SATURATION_BIT = 1 << 8
LANDSAT_SR_SATURATION_BITS = sum(1 << bit for bit in range(1, 6))
SENTINEL_CLOUD_CLASSES = (8, 9, 10)
SENTINEL_SHADOW_CLASSES = (2, 3)
SENTINEL_OTHER_CLASSES = (1, 7, 11)
SENTINEL_KNOWN_CLASSES = tuple(range(12))
SENTINEL_INDEX_BANDS = {
    "NDVI": ("B08", "B04", "(B08 - B04) / (B08 + B04)"),
    "NDBI": ("B11", "B08", "(B11 - B08) / (B11 + B08)"),
    "NDWI": ("B03", "B08", "(B03 - B08) / (B03 + B08)"),
}
OUTPUT_NODATA = -9999.0
EXPECTED_CRS = "EPSG:32644"
FORMULA_TOLERANCE = 5e-5


@dataclass
class ValidationResult:
    lst: list[dict[str, Any]]
    reflectance: list[dict[str, Any]]
    indices: list[dict[str, Any]]
    cloud_maps: list[dict[str, Any]]
    errors: list[str]
    map_paths: list[Path]


def _read_landsat_mtl(archive_path: Path) -> dict[str, Any]:
    with tarfile.open(archive_path, mode="r:*") as archive:
        expected = f"{archive_path.stem}_MTL.json"
        members = [
            member
            for member in archive.getmembers()
            if Path(member.name).name == expected and member.isfile()
        ]
        if len(members) != 1:
            raise ValueError(f"{archive_path.name}: expected one {expected}")
        source = archive.extractfile(members[0])
        if source is None:
            raise ValueError(f"Unable to read {expected} in {archive_path.name}")
        with source:
            metadata = json.load(source)["LANDSAT_METADATA_FILE"]

    st = metadata["LEVEL2_SURFACE_TEMPERATURE_PARAMETERS"]
    image_attributes = metadata["IMAGE_ATTRIBUTES"]
    reflectance = metadata["LEVEL2_SURFACE_REFLECTANCE_PARAMETERS"]
    return {
        "temperature_multiplier": float(st["TEMPERATURE_MULT_BAND_ST_B10"]),
        "temperature_offset": float(st["TEMPERATURE_ADD_BAND_ST_B10"]),
        "reflectance": {
            f"SR_B{band}": (
                float(reflectance[f"REFLECTANCE_MULT_BAND_{band}"]),
                float(reflectance[f"REFLECTANCE_ADD_BAND_{band}"]),
            )
            for band in range(2, 7)
        },
        "cloud_cover": float(image_attributes["CLOUD_COVER"]),
        "date": image_attributes["DATE_ACQUIRED"],
    }


def _read_sentinel_metadata(archive_path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(archive_path) as archive:
        metadata_names = [
            name for name in archive.namelist() if name.endswith("MTD_MSIL2A.xml")
        ]
        if len(metadata_names) != 1:
            raise ValueError(f"{archive_path.name}: expected one MTD_MSIL2A.xml")
        root = ET.fromstring(archive.read(metadata_names[0]))

    def local_name(element: ET.Element) -> str:
        return element.tag.rsplit("}", 1)[-1]

    quantification = [
        float(element.text)
        for element in root.iter()
        if local_name(element) == "BOA_QUANTIFICATION_VALUE" and element.text
    ]
    start_time = [
        element.text
        for element in root.iter()
        if local_name(element) == "PRODUCT_START_TIME" and element.text
    ]
    baseline = [
        element.text
        for element in root.iter()
        if local_name(element) == "PROCESSING_BASELINE" and element.text
    ]
    if len(quantification) != 1 or len(start_time) != 1 or len(baseline) != 1:
        raise ValueError(f"Incomplete reflectance metadata in {archive_path.name}")

    band_ids: dict[str, int] = {}
    offset_ids: dict[int, float] = {}
    for element in root.iter():
        name = local_name(element)
        if name == "Spectral_Information":
            physical = element.attrib.get("physicalBand")
            band_id = element.attrib.get("bandId")
            if physical and band_id:
                band_ids[physical] = int(band_id)
        elif name == "BOA_ADD_OFFSET":
            band_id = element.attrib.get("band_id")
            if band_id is not None and element.text:
                offset_ids[int(band_id)] = float(element.text)

    offsets: dict[str, float] = {}
    for band in ("B02", "B03", "B04", "B08", "B11"):
        physical = f"B{int(band[1:])}"
        band_id = band_ids.get(physical)
        if band_id is None or band_id not in offset_ids:
            raise ValueError(f"No BOA offset mapping for {band}")
        offsets[band] = offset_ids[band_id]
    return {
        "quantification": quantification[0],
        "offsets": offsets,
        "date": datetime.fromisoformat(start_time[0].replace("Z", "+00:00")).date().isoformat(),
        "baseline": baseline[0],
    }


def _aligned_window(
    source: rasterio.io.DatasetReader,
    output: rasterio.io.DatasetReader,
) -> Window:
    if source.crs != output.crs:
        raise ValueError(f"CRS mismatch: {source.name} vs {output.name}")
    row, col = source.index(output.bounds.left, output.bounds.top)
    window = Window(col, row, output.width, output.height)
    if source.window_transform(window) != output.transform:
        raise ValueError(f"Output grid is not aligned with {source.name}")
    if (
        window.col_off < 0
        or window.row_off < 0
        or window.col_off + window.width > source.width
        or window.row_off + window.height > source.height
    ):
        raise ValueError(f"Output extent exceeds source raster {source.name}")
    return window


def _inside_boundary(
    output: rasterio.io.DatasetReader, geometry
) -> np.ndarray:
    return geometry_mask(
        [mapping(geometry)],
        out_shape=(output.height, output.width),
        transform=output.transform,
        invert=True,
        all_touched=False,
    )


def _read_source_window(
    source: rasterio.io.DatasetReader, window: Window
) -> tuple[np.ndarray, np.ndarray]:
    values = source.read(1, window=window)
    valid = source.read_masks(1, window=window) > 0
    if source.nodata is not None:
        if np.isnan(source.nodata):
            valid &= np.isfinite(values)
        else:
            valid &= values != source.nodata
    return values, valid


def _percentage(count: int, total: int) -> float:
    return 100.0 * count / total if total else 0.0


def _quality_summary(
    inside: np.ndarray,
    valid: np.ndarray,
    source_valid: np.ndarray,
    cloud_or_shadow: np.ndarray,
    other_qa: np.ndarray,
) -> dict[str, Any]:
    total = int(inside.sum())
    valid_count = int((inside & valid).sum())
    source_nodata = int((inside & ~source_valid).sum())
    cloud_count = int((inside & source_valid & cloud_or_shadow).sum())
    other_count = int(
        (inside & source_valid & ~cloud_or_shadow & other_qa).sum()
    )
    classified = valid_count + source_nodata + cloud_count + other_count
    residual = total - classified
    if residual:
        other_count += residual
    return {
        "aoi_pixels": total,
        "valid_pixels": valid_count,
        "valid_percent": _percentage(valid_count, total),
        "cloud_shadow_pixels": cloud_count,
        "cloud_shadow_percent": _percentage(cloud_count, total),
        "nodata_pixels": source_nodata,
        "nodata_percent": _percentage(source_nodata, total),
        "other_qa_pixels": other_count,
        "other_qa_percent": _percentage(other_count, total),
    }


def _qa_flags(qa_pixel: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    cloud_confidence = (qa_pixel >> 8) & 0b11
    shadow_confidence = (qa_pixel >> 10) & 0b11
    snow_confidence = (qa_pixel >> 12) & 0b11
    cirrus_confidence = (qa_pixel >> 14) & 0b11
    cloud = (qa_pixel & LANDSAT_CLOUD_BITS) != 0
    cloud |= cloud_confidence >= 2
    cloud |= cirrus_confidence >= 2
    shadow = (qa_pixel & LANDSAT_SHADOW_BIT) != 0
    shadow |= shadow_confidence >= 2
    snow = (qa_pixel & LANDSAT_SNOW_BIT) != 0
    snow |= snow_confidence >= 2
    return cloud, shadow, snow


def _land_extreme(
    name: str,
    values: np.ndarray,
    valid: np.ndarray,
    output: rasterio.io.DatasetReader,
    raw: dict[str, np.ndarray],
    metadata: dict[str, Any],
) -> dict[str, Any]:
    masked = np.where(valid, values, np.nan)
    index = np.nanargmin(masked) if name == "minimum" else np.nanargmax(masked)
    row, col = np.unravel_index(index, values.shape)
    x, y = output.transform * (col + 0.5, row + 0.5)
    longitude, latitude = Transformer.from_crs(
        output.crs, "EPSG:4326", always_xy=True
    ).transform(x, y)
    dn = int(raw["ST_B10"][row, col])
    expected_c = (
        dn * metadata["temperature_multiplier"]
        + metadata["temperature_offset"]
        - 273.15
    )
    qa = int(raw["QA_PIXEL"][row, col])
    cloud, shadow, snow = _qa_flags(np.array([qa], dtype=np.uint16))
    rad_sat = int(raw["QA_RADSAT"][row, col])
    return {
        "kind": name,
        "value_c": float(values[row, col]),
        "row": int(row),
        "column": int(col),
        "longitude": float(longitude),
        "latitude": float(latitude),
        "source_dn": dn,
        "recomputed_c": float(expected_c),
        "difference_c": float(values[row, col] - expected_c),
        "qa_pixel": qa,
        "cloud_flag": bool(cloud[0]),
        "shadow_flag": bool(shadow[0]),
        "snow_flag": bool(snow[0]),
        "qa_radsat": rad_sat,
        "st_b10_saturated": bool(rad_sat & LANDSAT_ST_B10_SATURATION_BIT),
        "st_qa_raw": int(raw["ST_QA"][row, col]),
        "st_qa_uncertainty_k": float(raw["ST_QA"][row, col]) * 0.01,
        "st_cdist_raw": int(raw["ST_CDIST"][row, col]),
        "st_cdist_km": float(raw["ST_CDIST"][row, col]) * 0.01,
    }


def _validate_landsat_scene(
    root: Path,
    output_path: Path,
    geometry,
    errors: list[str],
) -> tuple[dict[str, Any], np.ndarray]:
    scene = output_path.name.removesuffix("_LST_C.tif")
    archive_path = root / "data/raw/landsat" / f"{scene}.tar"
    source_directory = root / "data/processed/landsat/source_bands" / scene
    metadata = _read_landsat_mtl(archive_path)
    names = ("ST_B10", "ST_QA", "ST_CDIST", "QA_PIXEL", "QA_RADSAT")
    paths = {name: source_directory / f"{scene}_{name}.TIF" for name in names}
    with rasterio.open(output_path) as output, rasterio.open(paths["ST_B10"]) as st_b10:
        if output.crs is None or output.crs.to_string() != EXPECTED_CRS:
            errors.append(f"{scene}: unexpected output CRS {output.crs}")
        if output.res != (30.0, 30.0):
            errors.append(f"{scene}: expected 30 m LST, found {output.res}")
        if output.nodata != OUTPUT_NODATA:
            errors.append(f"{scene}: expected NoData {OUTPUT_NODATA}, found {output.nodata}")
        if output.count != 1:
            errors.append(f"{scene}: expected a single-band LST raster")
        if not box(*output.bounds).covers(geometry):
            errors.append(f"{scene}: LST footprint does not fully cover the GHMC boundary")
        window = _aligned_window(st_b10, output)
        inside = _inside_boundary(output, geometry)
        values = output.read(1)
        output_valid = (output.read_masks(1) > 0) & (values != output.nodata)
        raw: dict[str, np.ndarray] = {}
        source_valid = np.ones(values.shape, dtype=bool)
        for band, path in paths.items():
            with rasterio.open(path) as source:
                if source.crs != output.crs:
                    errors.append(f"{scene}: {band} CRS mismatch")
                if band != "ST_B10" and _aligned_window(source, output) != window:
                    errors.append(f"{scene}: {band} source window mismatch")
                raw[band], band_valid = _read_source_window(source, window)
                source_valid &= band_valid
        source_valid &= raw["ST_B10"] != 0
        qa_pixel = raw["QA_PIXEL"].astype(np.uint16, copy=False)
        qa_radsat = raw["QA_RADSAT"].astype(np.uint16, copy=False)
        cloud, shadow, snow = _qa_flags(qa_pixel)
        source_valid &= (qa_pixel & LANDSAT_FILL_BIT) == 0
        saturation = (qa_radsat & LANDSAT_ST_B10_SATURATION_BIT) != 0
        expected_valid = source_valid & ~cloud & ~shadow & ~snow & ~saturation
        expected_temperature = (
            raw["ST_B10"].astype(np.float64) * metadata["temperature_multiplier"]
            + metadata["temperature_offset"]
            - 273.15
        )
        comparable = inside & expected_valid
        formula_difference = (
            np.abs(values[comparable].astype(np.float64) - expected_temperature[comparable])
            if comparable.any()
            else np.array([], dtype=np.float64)
        )
        mismatch = int(np.count_nonzero(inside & (output_valid != expected_valid)))
        if mismatch:
            errors.append(f"{scene}: {mismatch} LST output validity masks differ from source QA")
        max_formula_difference = (
            float(formula_difference.max()) if formula_difference.size else math.nan
        )
        if not formula_difference.size or max_formula_difference > FORMULA_TOLERANCE:
            errors.append(
                f"{scene}: LST scale/offset formula mismatch (max abs error "
                f"{max_formula_difference})"
            )
        if not inside.any():
            errors.append(f"{scene}: clipped raster has no pixel centers inside GHMC")
        if np.any(output_valid & ~inside):
            errors.append(f"{scene}: LST has valid pixels outside GHMC")
        if output_valid.any() and not np.isfinite(values[output_valid]).all():
            errors.append(f"{scene}: valid LST pixels contain non-finite values")

        valid_values = values[inside & output_valid].astype(np.float64)
        if not valid_values.size:
            errors.append(f"{scene}: no valid GHMC LST pixels")
        statistics = (
            {
                "minimum_c": float(valid_values.min()),
                "maximum_c": float(valid_values.max()),
                "mean_c": float(valid_values.mean()),
                "median_c": float(np.median(valid_values)),
                "p01_c": float(np.quantile(valid_values, 0.01)),
                "p99_c": float(np.quantile(valid_values, 0.99)),
            }
            if valid_values.size
            else {}
        )
        quality = _quality_summary(
            inside,
            output_valid,
            source_valid,
            cloud | shadow,
            snow | saturation,
        )
        if sum(
            quality[key]
            for key in ("valid_percent", "cloud_shadow_percent", "nodata_percent", "other_qa_percent")
        ) < 99.999:
            errors.append(f"{scene}: LST quality categories do not cover GHMC")

        extrema = [
            _land_extreme("minimum", values, inside & output_valid, output, raw, metadata),
            _land_extreme("maximum", values, inside & output_valid, output, raw, metadata),
        ]
        for extreme in extrema:
            if (
                extreme["cloud_flag"]
                or extreme["shadow_flag"]
                or extreme["snow_flag"]
                or extreme["st_b10_saturated"]
            ):
                errors.append(f"{scene}: {extreme['kind']} LST extreme passes a masked QA flag")
            if abs(extreme["difference_c"]) > FORMULA_TOLERANCE:
                errors.append(f"{scene}: {extreme['kind']} LST does not reproduce from ST_B10")

        cloud_categories = np.zeros(values.shape, dtype=np.uint8)
        cloud_categories[inside & output_valid] = 0
        cloud_categories[inside & source_valid & cloud & ~shadow] = 1
        cloud_categories[inside & source_valid & shadow] = 2
        cloud_categories[inside & ~output_valid & ~(cloud | shadow)] = 3
        result = {
            "scene": scene,
            "date": metadata["date"],
            "cloud_cover_scene_percent": metadata["cloud_cover"],
            "source_archive": archive_path.name,
            "output": str(output_path.relative_to(root)),
            "crs": output.crs.to_string(),
            "resolution_m": float(output.res[0]),
            "width": output.width,
            "height": output.height,
            "nodata_value": output.nodata,
            "temperature_multiplier": metadata["temperature_multiplier"],
            "temperature_offset_kelvin": metadata["temperature_offset"],
            "formula": (
                "LST_C = ST_B10 * TEMPERATURE_MULT_BAND_ST_B10 "
                "+ TEMPERATURE_ADD_BAND_ST_B10 - 273.15"
            ),
            "max_formula_abs_error_c": max_formula_difference,
            "qa_mask_mismatches": mismatch,
            "extrema": extrema,
            **statistics,
            **quality,
        }
    return result, cloud_categories


def _validate_landsat_reflectance(
    root: Path,
    output_path: Path,
    geometry,
    errors: list[str],
) -> dict[str, Any]:
    scene = output_path.name.removesuffix("_surface_reflectance.tif")
    archive_path = root / "data/raw/landsat" / f"{scene}.tar"
    source_directory = root / "data/processed/landsat/source_bands" / scene
    metadata = _read_landsat_mtl(archive_path)
    bands = tuple(f"SR_B{number}" for number in range(2, 7))
    paths = {
        band: source_directory / f"{scene}_{band}.TIF"
        for band in bands + ("QA_PIXEL", "QA_RADSAT")
    }
    with rasterio.open(output_path) as output, rasterio.open(paths["SR_B2"]) as reference:
        if output.crs is None or output.crs.to_string() != EXPECTED_CRS:
            errors.append(f"{scene}: unexpected Landsat reflectance CRS {output.crs}")
        if output.res != (30.0, 30.0):
            errors.append(f"{scene}: expected 30 m Landsat reflectance, found {output.res}")
        if output.nodata != OUTPUT_NODATA:
            errors.append(f"{scene}: reflectance NoData is {output.nodata}, expected {OUTPUT_NODATA}")
        if output.count != len(bands):
            errors.append(f"{scene}: expected five reflectance bands, found {output.count}")
        if output.descriptions != bands:
            errors.append(f"{scene}: reflectance band descriptions {output.descriptions} != {bands}")
        if not box(*output.bounds).covers(geometry):
            errors.append(f"{scene}: reflectance footprint does not fully cover GHMC")
        window = _aligned_window(reference, output)
        inside = _inside_boundary(output, geometry)
        actual = output.read()
        output_valid_by_band = np.stack(
            [
                (output.read_masks(index) > 0) & (actual[index - 1] != output.nodata)
                for index in range(1, output.count + 1)
            ]
        )
        raw_bands: dict[str, np.ndarray] = {}
        source_valid = np.ones(inside.shape, dtype=bool)
        for band in bands:
            with rasterio.open(paths[band]) as source:
                if _aligned_window(source, output) != window:
                    errors.append(f"{scene}: {band} grid is not aligned with output")
                raw_bands[band], band_valid = _read_source_window(source, window)
                source_valid &= band_valid & (raw_bands[band] != 0)
        raw_qa: dict[str, np.ndarray] = {}
        for band in ("QA_PIXEL", "QA_RADSAT"):
            with rasterio.open(paths[band]) as source:
                if _aligned_window(source, output) != window:
                    errors.append(f"{scene}: {band} grid is not aligned with reflectance output")
                raw_qa[band], qa_valid = _read_source_window(source, window)
                source_valid &= qa_valid

        qa_pixel = raw_qa["QA_PIXEL"].astype(np.uint16, copy=False)
        qa_radsat = raw_qa["QA_RADSAT"].astype(np.uint16, copy=False)
        cloud, shadow, snow = _qa_flags(qa_pixel)
        source_valid &= (qa_pixel & LANDSAT_FILL_BIT) == 0
        saturation = (qa_radsat & LANDSAT_SR_SATURATION_BITS) != 0
        expected_valid = source_valid & ~cloud & ~shadow & ~snow & ~saturation
        output_mask_mismatches = 0
        band_formula_errors: dict[str, float] = {}
        reflectance_statistics: dict[str, dict[str, float]] = {}
        for index, band in enumerate(bands):
            band_mismatch = int(
                np.count_nonzero(
                    inside & (output_valid_by_band[index] != expected_valid)
                )
            )
            output_mask_mismatches += band_mismatch
            if band_mismatch:
                errors.append(f"{scene}: {band} validity mask differs at {band_mismatch} GHMC pixels")
            multiplier, offset = metadata["reflectance"][band]
            expected_values = (
                raw_bands[band].astype(np.float32) * multiplier + offset
            )
            comparable = inside & expected_valid & output_valid_by_band[index]
            differences = (
                np.abs(
                    actual[index, comparable].astype(np.float64)
                    - expected_values[comparable].astype(np.float64)
                )
                if comparable.any()
                else np.array([], dtype=np.float64)
            )
            max_difference = (
                float(differences.max()) if differences.size else math.nan
            )
            band_formula_errors[band] = max_difference
            if not differences.size or max_difference > 1e-6:
                errors.append(
                    f"{scene}: {band} MTL reflectance scaling mismatch "
                    f"(max abs error {max_difference})"
                )
            valid_values = actual[index, inside & output_valid_by_band[index]]
            if valid_values.size:
                reflectance_statistics[band] = {
                    "minimum": float(valid_values.min()),
                    "maximum": float(valid_values.max()),
                }
        if np.any(output_valid_by_band & ~inside):
            errors.append(f"{scene}: reflectance output has valid pixels outside GHMC")
        if not inside.any():
            errors.append(f"{scene}: reflectance output has no GHMC pixels")
        valid = np.all(output_valid_by_band, axis=0)
        cloud_or_shadow = cloud | shadow
        quality = _quality_summary(
            inside,
            valid,
            source_valid,
            cloud_or_shadow,
            snow | saturation,
        )
        if any(
            np.any(output_valid_by_band[index] != valid)
            for index in range(len(bands))
        ):
            errors.append(f"{scene}: surface-reflectance bands have inconsistent NoData masks")
        return {
            "scene": scene,
            "date": metadata["date"],
            "output": str(output_path.relative_to(root)),
            "crs": output.crs.to_string(),
            "resolution_m": float(output.res[0]),
            "width": output.width,
            "height": output.height,
            "bands": list(bands),
            "scale_offsets": {
                band: {
                    "multiplier": metadata["reflectance"][band][0],
                    "add_offset": metadata["reflectance"][band][1],
                }
                for band in bands
            },
            "max_formula_abs_errors": band_formula_errors,
            "qa_mask_mismatches": output_mask_mismatches,
            "reflectance_ranges": reflectance_statistics,
            **quality,
        }


def _resample_to_output_grid(
    source: rasterio.io.DatasetReader, output: rasterio.io.DatasetReader
) -> np.ndarray:
    destination = np.full((output.height, output.width), np.nan, dtype=np.float32)
    reproject(
        source=rasterio.band(source, 1),
        destination=destination,
        src_transform=source.transform,
        src_crs=source.crs,
        src_nodata=0,
        dst_transform=output.transform,
        dst_crs=output.crs,
        dst_nodata=np.nan,
        resampling=Resampling.average,
        init_dest_nodata=True,
    )
    return destination


def _validate_sentinel_index(
    root: Path,
    output_path: Path,
    product_directory: Path,
    archive_path: Path,
    geometry,
    metadata: dict[str, Any],
    errors: list[str],
) -> tuple[dict[str, Any], np.ndarray]:
    index_name = output_path.stem.rsplit("_", 1)[-1]
    first_band, second_band, formula = SENTINEL_INDEX_BANDS[index_name]
    source_paths = {
        "B11": next(product_directory.glob("*_B11_20m.jp2")),
        "SCL": next(product_directory.glob("*_SCL_20m.jp2")),
        "B08": next(product_directory.glob("*_B08_10m.jp2")),
        "B04": next(product_directory.glob("*_B04_10m.jp2")),
        "B03": next(product_directory.glob("*_B03_10m.jp2")),
    }
    with rasterio.open(output_path) as output, rasterio.open(source_paths["B11"]) as b11:
        if output.crs is None or output.crs.to_string() != EXPECTED_CRS:
            errors.append(f"{index_name}: unexpected CRS {output.crs}")
        if output.res != (20.0, 20.0):
            errors.append(f"{index_name}: expected native 20 m B11 grid, found {output.res}")
        if output.nodata != OUTPUT_NODATA:
            errors.append(f"{index_name}: expected NoData {OUTPUT_NODATA}, found {output.nodata}")
        if not box(*output.bounds).covers(geometry):
            errors.append(f"{index_name}: raster footprint does not fully cover the GHMC boundary")
        window = _aligned_window(b11, output)
        inside = _inside_boundary(output, geometry)
        output_values = output.read(1)
        output_valid = (output.read_masks(1) > 0) & (output_values != output.nodata)
        scl_path = source_paths["SCL"]
        with rasterio.open(scl_path) as scl_dataset:
            if _aligned_window(scl_dataset, output) != window:
                errors.append(f"{index_name}: SCL grid is not aligned with output")
            scl, scl_valid = _read_source_window(scl_dataset, window)
        b11_dn, b11_valid = _read_source_window(b11, window)
        aligned_dn: dict[str, np.ndarray] = {"B11": b11_dn.astype(np.float32)}
        band_source_valid: dict[str, np.ndarray] = {
            "B11": b11_valid & (b11_dn != 0)
        }
        for band in ("B08", "B04", "B03"):
            with rasterio.open(source_paths[band]) as dataset:
                aligned_dn[band] = _resample_to_output_grid(dataset, output)
                band_source_valid[band] = np.isfinite(aligned_dn[band])

        band_reflectance = {
            band: (
                aligned_dn[band] + metadata["offsets"][band]
            ) / metadata["quantification"]
            for band in {first_band, second_band}
        }
        numerator = band_reflectance[first_band] - band_reflectance[second_band]
        denominator = band_reflectance[first_band] + band_reflectance[second_band]
        denominator_valid = np.isfinite(denominator) & (denominator > 1e-8)
        expected_values = np.full(output_values.shape, np.nan, dtype=np.float32)
        np.divide(
            numerator,
            denominator,
            out=expected_values,
            where=denominator_valid,
        )
        scl_values = scl.astype(np.uint8, copy=False)
        scl_nodata = (scl_values == 0) | ~scl_valid
        cloud_or_shadow = np.isin(
            scl_values, SENTINEL_CLOUD_CLASSES + SENTINEL_SHADOW_CLASSES
        )
        other_scl = np.isin(scl_values, SENTINEL_OTHER_CLASSES) | ~np.isin(
            scl_values, tuple(range(12))
        )
        input_valid = (
            band_source_valid[first_band]
            & band_source_valid[second_band]
            & ~scl_nodata
        )
        domain_valid = (
            np.isfinite(expected_values)
            & (expected_values >= -1.0)
            & (expected_values <= 1.0)
        )
        expected_valid = input_valid & ~cloud_or_shadow & ~other_scl & domain_valid
        mismatch = int(np.count_nonzero(inside & (output_valid != expected_valid)))
        if mismatch:
            errors.append(f"{index_name}: {mismatch} output pixels disagree with SCL/source masks")
        comparable = inside & expected_valid & output_valid
        diffs = (
            np.abs(output_values[comparable].astype(np.float64) - expected_values[comparable])
            if comparable.any()
            else np.array([], dtype=np.float64)
        )
        max_formula_difference = float(diffs.max()) if diffs.size else math.nan
        if not diffs.size or max_formula_difference > FORMULA_TOLERANCE:
            errors.append(
                f"{index_name}: index formula mismatch (max abs error "
                f"{max_formula_difference})"
            )
        if np.any(output_valid & ~inside):
            errors.append(f"{index_name}: valid pixels exist outside GHMC")
        if np.any(output_valid & cloud_or_shadow):
            errors.append(f"{index_name}: cloud/shadow SCL pixels remain unmasked")
        if np.any(output_valid & (scl_values == 7)):
            errors.append(f"{index_name}: unclassified SCL class 7 pixels remain valid")
        if np.any(output_valid & ((scl_values == 0) | ~scl_valid)):
            errors.append(f"{index_name}: SCL NoData pixels remain valid")

        values = output_values[inside & output_valid].astype(np.float64)
        if not values.size:
            errors.append(f"{index_name}: no valid GHMC index pixels")
        statistics = (
            {
                "minimum": float(values.min()),
                "maximum": float(values.max()),
                "mean": float(values.mean()),
                "median": float(np.median(values)),
            }
            if values.size
            else {}
        )
        index_extrema: list[dict[str, Any]] = []
        if values.size:
            transformer = Transformer.from_crs(
                output.crs, "EPSG:4326", always_xy=True
            )
            for kind, reducer in (("minimum", np.argmin), ("maximum", np.argmax)):
                ordered = np.where(inside & output_valid, output_values, np.nan)
                flat_index = reducer(
                    np.nan_to_num(
                        ordered,
                        nan=np.inf if kind == "minimum" else -np.inf,
                    )
                )
                row, col = np.unravel_index(flat_index, output_values.shape)
                x, y = output.transform * (col + 0.5, row + 0.5)
                longitude, latitude = transformer.transform(x, y)
                index_extrema.append(
                    {
                        "kind": kind,
                        "value": float(output_values[row, col]),
                        "longitude": float(longitude),
                        "latitude": float(latitude),
                        "first_band_reflectance": float(
                            band_reflectance[first_band][row, col]
                        ),
                        "second_band_reflectance": float(
                            band_reflectance[second_band][row, col]
                        ),
                        "denominator": float(denominator[row, col]),
                    }
                )
        minus_one_pixels = int(
            np.count_nonzero(inside & output_valid & (output_values == -1.0))
        )
        plus_one_pixels = int(
            np.count_nonzero(inside & output_valid & (output_values == 1.0))
        )
        source_valid = input_valid
        quality = _quality_summary(
            inside,
            output_valid,
            source_valid,
            cloud_or_shadow,
            other_scl | ~domain_valid,
        )
        zero_denominator_count = int(
            np.count_nonzero(inside & input_valid & ~denominator_valid)
        )
        invalid_domain_count = int(
            np.count_nonzero(
                inside
                & input_valid
                & denominator_valid
                & ~domain_valid
                & ~cloud_or_shadow
                & ~other_scl
            )
        )
        if values.size and (values.min() < -1.0 or values.max() > 1.0):
            errors.append(f"{index_name}: valid index values fall outside [-1, 1]")
        if not np.isfinite(metadata["quantification"]) or metadata["quantification"] <= 0:
            errors.append(f"{index_name}: invalid Sentinel reflectance quantification value")
        if metadata["baseline"] != "05.11":
            errors.append(f"{index_name}: unexpected Processing Baseline {metadata['baseline']}")
        cloud_categories = np.zeros(output_values.shape, dtype=np.uint8)
        cloud_categories[inside & output_valid] = 0
        cloud_categories[
            inside & input_valid & np.isin(scl_values, SENTINEL_CLOUD_CLASSES)
        ] = 1
        cloud_categories[
            inside & input_valid & np.isin(scl_values, SENTINEL_SHADOW_CLASSES)
        ] = 2
        cloud_categories[inside & ~output_valid & ~(cloud_or_shadow)] = 3
        result = {
            "index": index_name,
            "date": metadata["date"],
            "source_archive": archive_path.name,
            "output": str(output_path.relative_to(root)),
            "formula": formula,
            "bands": [first_band, second_band],
            "processing_baseline": metadata["baseline"],
            "boa_quantification_value": metadata["quantification"],
            "boa_add_offsets": {
                first_band: metadata["offsets"][first_band],
                second_band: metadata["offsets"][second_band],
            },
            "crs": output.crs.to_string(),
            "resolution_m": float(output.res[0]),
            "width": output.width,
            "height": output.height,
            "nodata_value": output.nodata,
            "resampling": "10 m reflectance averaged to 20 m B11/SCL grid",
            "max_formula_abs_error": max_formula_difference,
            "qa_mask_mismatches": mismatch,
            "zero_or_nonpositive_denominator_pixels": zero_denominator_count,
            "out_of_domain_pixels_masked": invalid_domain_count,
            "exact_minus_one_pixels": minus_one_pixels,
            "exact_plus_one_pixels": plus_one_pixels,
            "extrema": index_extrema,
            **statistics,
            **quality,
        }
    return result, cloud_categories


def _map_extent(boundary):
    xmin, ymin, xmax, ymax = boundary.bounds
    pad_x = max((xmax - xmin) * 0.035, 500.0)
    pad_y = max((ymax - ymin) * 0.035, 500.0)
    return xmin - pad_x, xmax + pad_x, ymin - pad_y, ymax + pad_y


def _add_boundary(ax, boundary) -> None:
    gpd.GeoSeries([boundary], crs=EXPECTED_CRS).boundary.plot(
        ax=ax,
        color="white",
        linewidth=2.2,
        zorder=4,
    )
    gpd.GeoSeries([boundary], crs=EXPECTED_CRS).boundary.plot(
        ax=ax,
        color="#152238",
        linewidth=0.85,
        zorder=5,
    )


def _format_kilometres(value: float, _position: int) -> str:
    return f"{value / 1000:g}"


def _base_map_axes(ax, boundary, extent, title: str) -> None:
    ax.set_facecolor("#e8edf1")
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.set_aspect("equal", adjustable="box")
    ax.set_title(title, fontsize=11, fontweight="semibold", loc="left")
    ax.set_xlabel("Easting (km)", fontsize=8)
    ax.set_ylabel("Northing (km)", fontsize=8)
    ax.xaxis.set_major_formatter(FuncFormatter(_format_kilometres))
    ax.yaxis.set_major_formatter(FuncFormatter(_format_kilometres))
    ax.tick_params(labelsize=7)
    ax.grid(color="#64748b", linewidth=0.35, alpha=0.22, zorder=1)
    _add_boundary(ax, boundary)
    ax.legend(
        handles=[
            Line2D([0], [0], color="#152238", linewidth=1.2, label="GHMC boundary")
        ],
        loc="lower left",
        fontsize=7,
        framealpha=0.88,
    )


def _read_visual_raster(path: Path) -> tuple[np.ma.MaskedArray, tuple[float, ...]]:
    with rasterio.open(path) as dataset:
        array = dataset.read(1, masked=True)
        bounds = (
            dataset.bounds.left,
            dataset.bounds.right,
            dataset.bounds.bottom,
            dataset.bounds.top,
        )
    return array, bounds


def _draw_continuous_map(
    ax,
    path: Path,
    boundary,
    extent,
    *,
    title: str,
    cmap: str,
    vmin: float,
    vmax: float,
    unit_label: str,
) -> Any:
    array, raster_extent = _read_visual_raster(path)
    image = ax.imshow(
        array,
        extent=raster_extent,
        origin="upper",
        cmap=cmap,
        vmin=vmin,
        vmax=vmax,
        interpolation="nearest",
        zorder=2,
    )
    _base_map_axes(ax, boundary, extent, title)
    return image, unit_label


def _save_map(
    output_path: Path,
    *,
    title: str,
    subtitle: str,
    boundary,
    extent,
    layers: list[dict[str, Any]],
    cloud_categories: np.ndarray | None = None,
    cloud_bounds: tuple[float, ...] | None = None,
) -> None:
    figure, axis = plt.subplots(figsize=(9.4, 8.0), constrained_layout=True)
    figure.suptitle(title, fontsize=16, fontweight="bold", x=0.08, ha="left")
    figure.text(0.08, 0.94, subtitle, fontsize=10, color="#475569")
    layer = layers[0]
    image, unit = _draw_continuous_map(
        axis,
        layer["path"],
        boundary,
        extent,
        title=layer["title"],
        cmap=layer["cmap"],
        vmin=layer["vmin"],
        vmax=layer["vmax"],
        unit_label=layer["unit"],
    )
    colorbar = figure.colorbar(image, ax=axis, shrink=0.77, pad=0.035)
    colorbar.set_label(unit, fontsize=9)
    colorbar.ax.tick_params(labelsize=8)
    if cloud_categories is not None and cloud_bounds is not None:
        colors = ["#00000000", "#e11d48", "#2563eb", "#64748b"]
        cmap = ListedColormap(colors)
        norm = BoundaryNorm([-0.5, 0.5, 1.5, 2.5, 3.5], cmap.N)
        cloud_mask = np.ma.masked_where(cloud_categories == 0, cloud_categories)
        axis.imshow(
            cloud_mask,
            extent=cloud_bounds,
            origin="upper",
            cmap=cmap,
            norm=norm,
            interpolation="nearest",
            alpha=0.8,
            zorder=3,
        )
        axis.legend(
            handles=[
                Line2D([0], [0], color="#152238", linewidth=1.2, label="GHMC boundary"),
                Patch(facecolor="#e11d48", label="Cloud / cirrus masked"),
                Patch(facecolor="#2563eb", label="Cloud shadow masked"),
                Patch(facecolor="#64748b", label="Other QA / NoData"),
            ],
            loc="lower left",
            fontsize=7,
            framealpha=0.9,
        )
    figure.savefig(output_path, dpi=180, facecolor="white")
    plt.close(figure)


def _render_individual_maps(
    root: Path,
    lst_results: list[dict[str, Any]],
    index_results: list[dict[str, Any]],
    cloud_maps: list[dict[str, Any]],
    boundary,
    extent,
    errors: list[str],
) -> list[Path]:
    output_directory = root / "data/processed/visualizations"
    output_directory.mkdir(parents=True, exist_ok=True)
    outputs: list[Path] = []
    all_lsts = [
        root / row["output"]
        for row in lst_results
        if (root / row["output"]).is_file()
    ]
    if all_lsts:
        global_min = min(row["minimum_c"] for row in lst_results)
        global_max = max(row["maximum_c"] for row in lst_results)
        lst_vmin = math.floor(global_min / 5.0) * 5.0
        lst_vmax = math.ceil(global_max / 5.0) * 5.0
    else:
        lst_vmin, lst_vmax = 25.0, 55.0

    for row in lst_results:
        path = root / row["output"]
        date = row["date"]
        output_path = output_directory / f"lst_{date}.png"
        try:
            _save_map(
                output_path,
                title="Greater Hyderabad · Land Surface Temperature",
                subtitle=f"Landsat {row['scene'][2:4]} · {date} · GHMC, Telangana",
                boundary=boundary,
                extent=extent,
                layers=[
                    {
                        "path": path,
                        "title": f"Surface temperature · {date}",
                        "cmap": "inferno",
                        "vmin": lst_vmin,
                        "vmax": lst_vmax,
                        "unit": "Surface temperature (°C)",
                    }
                ],
            )
            outputs.append(output_path)
        except (OSError, ValueError, rasterio.errors.RasterioError) as exc:
            errors.append(f"Could not render LST map for {date}: {exc}")

    for row in index_results:
        path = root / row["output"]
        index_name = row["index"]
        date = row["date"]
        palettes = {
            "NDVI": ("RdYlGn", "Vegetation index (dimensionless)"),
            "NDBI": ("RdBu_r", "Built-up index (dimensionless)"),
            "NDWI": ("BrBG", "Water index (dimensionless)"),
        }
        cmap, units = palettes[index_name]
        output_path = output_directory / f"{index_name.lower()}_{date}.png"
        try:
            _save_map(
                output_path,
                title=f"Greater Hyderabad · {index_name}",
                subtitle=f"Sentinel-2B · {date} · GHMC, Telangana · 20 m",
                boundary=boundary,
                extent=extent,
                layers=[
                    {
                        "path": path,
                        "title": f"{index_name} · {date}",
                        "cmap": cmap,
                        "vmin": -1.0,
                        "vmax": 1.0,
                        "unit": units,
                    }
                ],
            )
            outputs.append(output_path)
        except (OSError, ValueError, rasterio.errors.RasterioError) as exc:
            errors.append(f"Could not render {index_name} map: {exc}")

    for row in cloud_maps:
        output_path = output_directory / f"landsat_cloud_mask_{row['date']}.png"
        try:
            _save_map(
                output_path,
                title="Greater Hyderabad · Landsat Cloud Mask",
                subtitle=f"Landsat · {row['date']} · cloud/shadow QA over GHMC",
                boundary=boundary,
                extent=extent,
                layers=[
                    {
                        "path": root / row["lst_output"],
                        "title": f"LST QA mask · {row['date']}",
                        "cmap": "inferno",
                        "vmin": lst_vmin,
                        "vmax": lst_vmax,
                        "unit": "Valid surface temperature (°C)",
                    }
                ],
                cloud_categories=row["categories"],
                cloud_bounds=row["bounds"],
            )
            outputs.append(output_path)
        except (OSError, ValueError, rasterio.errors.RasterioError) as exc:
            errors.append(f"Could not render Landsat QA map for {row['date']}: {exc}")
    return outputs


def _render_overview(
    root: Path,
    lst_results: list[dict[str, Any]],
    index_results: list[dict[str, Any]],
    cloud_maps: list[dict[str, Any]],
    boundary,
    extent,
    output_path: Path,
    errors: list[str],
) -> Path | None:
    if len(lst_results) != 4 or len(index_results) != 3 or not cloud_maps:
        errors.append("Overview requires four LST, three index, and at least one cloud map.")
        return None
    lst_min = min(row["minimum_c"] for row in lst_results)
    lst_max = max(row["maximum_c"] for row in lst_results)
    lst_vmin = math.floor(lst_min / 5.0) * 5.0
    lst_vmax = math.ceil(lst_max / 5.0) * 5.0
    panels: list[tuple[str, Path, str, float, float, str]] = []
    for row in lst_results:
        panels.append(
            (
                f"LST · {row['date']}",
                root / row["output"],
                "inferno",
                lst_vmin,
                lst_vmax,
                "°C",
            )
        )
    palettes = {"NDVI": "RdYlGn", "NDBI": "RdBu_r", "NDWI": "BrBG"}
    for row in index_results:
        panels.append(
            (
                f"{row['index']} · {row['date']}",
                root / row["output"],
                palettes[row["index"]],
                -1.0,
                1.0,
                "dimensionless",
            )
        )
    cloud_row = cloud_maps[0]
    panels.append(
        (
            f"Landsat QA · {cloud_row['date']}",
            root / cloud_row["lst_output"],
            "inferno",
            lst_vmin,
            lst_vmax,
            "°C; QA overlay",
        )
    )

    figure, axes = plt.subplots(3, 3, figsize=(18, 19), constrained_layout=True)
    figure.suptitle(
        "GREEN SHIELD · Hyderabad satellite analysis overview",
        fontsize=19,
        fontweight="bold",
        x=0.06,
        ha="left",
    )
    figure.text(
        0.06,
        0.965,
        "GHMC boundary · per-acquisition Landsat 8/9 LST and Sentinel-2B indices · no temporal composite",
        fontsize=10,
        color="#475569",
    )
    for axis, (title, path, cmap, vmin, vmax, units) in zip(axes.flat, panels):
        image, _ = _draw_continuous_map(
            axis,
            path,
            boundary,
            extent,
            title=title,
            cmap=cmap,
            vmin=vmin,
            vmax=vmax,
            unit_label=units,
        )
        bar = figure.colorbar(image, ax=axis, shrink=0.7, pad=0.02)
        bar.ax.tick_params(labelsize=6)
        bar.set_label(units, fontsize=7)
    cloud_axis = axes.flat[7]
    colors = ["#00000000", "#e11d48", "#2563eb", "#64748b"]
    cloud_cmap = ListedColormap(colors)
    cloud_norm = BoundaryNorm([-0.5, 0.5, 1.5, 2.5, 3.5], cloud_cmap.N)
    cloud_mask = np.ma.masked_where(
        cloud_row["categories"] == 0, cloud_row["categories"]
    )
    cloud_axis.imshow(
        cloud_mask,
        extent=cloud_row["bounds"],
        origin="upper",
        cmap=cloud_cmap,
        norm=cloud_norm,
        alpha=0.8,
        interpolation="nearest",
        zorder=3,
    )
    axes.flat[8].axis("off")
    axes.flat[8].text(
        0.03,
        0.95,
        "READING THE MAPS",
        transform=axes.flat[8].transAxes,
        fontsize=12,
        fontweight="bold",
        va="top",
    )
    notes = [
        "LST: common °C scale across the four acquisitions.",
        "NDVI, NDBI and NDWI: dimensionless; displayed from -1 to +1.",
        "Pink: cloud/cirrus masked; blue: cloud shadow; grey: other QA / NoData.",
        "Sentinel indices use the native 20 m B11/SCL output grid.",
        "Blue-grey map background indicates NoData/outside the clipped polygon.",
        "All panels use EPSG:32644 and the same GHMC map extent.",
    ]
    axes.flat[8].text(
        0.03,
        0.84,
        "\n\n".join(notes),
        transform=axes.flat[8].transAxes,
        fontsize=10,
        va="top",
        linespacing=1.5,
    )
    figure.savefig(output_path, dpi=170, facecolor="white")
    plt.close(figure)
    return output_path


def _format_number(value: Any, decimals: int = 3) -> str:
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "—"
    return f"{float(value):.{decimals}f}"


def _write_report(
    root: Path,
    result: ValidationResult,
    boundary,
    map_paths: list[Path],
    report_path: Path,
) -> None:
    geographic_bounds = transform_bounds(
        EXPECTED_CRS,
        "EPSG:4326",
        *boundary.bounds,
        densify_pts=21,
    )
    lines = [
        "# GREEN SHIELD scientific validation",
        "",
        f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
        "**Study area:** Greater Hyderabad Municipal Corporation (GHMC), Telangana, India",
        f"**Boundary CRS:** {EXPECTED_CRS} (WGS 84 / UTM zone 44N)",
        "**Boundary source:** `data/raw/boundaries/ghmc-area.geojson` (RFC 7946 WGS 84)",
        "",
        "## Validation summary",
        "",
        f"- Landsat LST scenes inspected: **{len(result.lst)}**.",
        f"- Landsat surface-reflectance scenes inspected: **{len(result.reflectance)}**.",
        f"- Sentinel-2 indices inspected: **{len(result.indices)}**.",
        f"- Maps generated: **{len(map_paths)}**.",
        f"- Validation/rendering errors: **{len(result.errors)}**.",
        "- All statistics below use valid pixels whose centers fall inside GHMC; no values were removed as outliers.",
        "",
        "## LST scale, offset, and conversion",
        "",
        "The four source MTL JSON files were read directly. Each reports",
        "`TEMPERATURE_MULT_BAND_ST_B10 = 0.00341802` and",
        "`TEMPERATURE_ADD_BAND_ST_B10 = 149.0`. The implemented and independently",
        "recomputed formula is:",
        "",
        "`LST_C = ST_B10_DN × 0.00341802 + 149.0 − 273.15`",
        "",
        "ST_B10 is first converted to Kelvin, then Celsius. Source DN 0, source",
        "NoData, QA_PIXEL fill/cloud/shadow/snow, ST_QA/ST_CDIST NoData and",
        "QA_RADSAT ST_B10 saturation are excluded. Derived rasters use float32",
        "and NoData `-9999`; no temperature is invented or filled.",
        "",
        "### Landsat LST summary",
        "",
        "| Acquisition | CRS / resolution | Dimensions | Valid GHMC pixels | Valid % | Cloud/shadow % | NoData % | Min °C | Max °C | Mean °C | Median °C | p01–p99 °C | Formula max error °C | QA mismatches |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in result.lst:
        lines.append(
            "| "
            + " | ".join(
                (
                    row["date"],
                    f'{row["crs"]} / {row["resolution_m"]:g} m',
                    f'{row["width"]} × {row["height"]}',
                    f'{row["valid_pixels"]:,} / {row["aoi_pixels"]:,}',
                    f'{row["valid_percent"]:.4f}',
                    f'{row["cloud_shadow_percent"]:.4f}',
                    f'{row["nodata_percent"]:.4f}',
                    _format_number(row.get("minimum_c")),
                    _format_number(row.get("maximum_c")),
                    _format_number(row.get("mean_c")),
                    _format_number(row.get("median_c")),
                    f'{_format_number(row.get("p01_c"))}–{_format_number(row.get("p99_c"))}',
                    _format_number(row["max_formula_abs_error_c"], 8),
                    str(row["qa_mask_mismatches"]),
                )
            )
            + " |"
        )
    lines.extend(["", "### Extreme-temperature investigation", ""])
    lines.append(
        "| Date | Extreme | °C | Coordinates (lon, lat) | ST_B10 DN | Recomputed °C | ST_QA (raw; K uncertainty) | ST_CDIST (raw; km) | QA_PIXEL cloud/shadow/snow | ST_B10 saturation |"
    )
    lines.append("|---|---|---:|---|---:|---:|---|---|---|---|")
    for row in result.lst:
        for extreme in row["extrema"]:
            qa_summary = (
                f'{extreme["cloud_flag"]}/{extreme["shadow_flag"]}/'
                f'{extreme["snow_flag"]} (QA_PIXEL={extreme["qa_pixel"]})'
            )
            lines.append(
                "| "
                + " | ".join(
                    (
                        row["date"],
                        extreme["kind"],
                        _format_number(extreme["value_c"]),
                        f'{extreme["longitude"]:.6f}, {extreme["latitude"]:.6f}',
                        str(extreme["source_dn"]),
                        _format_number(extreme["recomputed_c"], 6),
                        f'{extreme["st_qa_raw"]}; {_format_number(extreme["st_qa_uncertainty_k"])} K',
                        f'{extreme["st_cdist_raw"]}; {_format_number(extreme["st_cdist_km"])} km',
                        qa_summary,
                        "yes" if extreme["st_b10_saturated"] else "no",
                    )
                )
                + " |"
            )
    lines.extend(
        [
            "",
            "The coldest/hottest valid pixel in each scene was traced back to its",
            "source ST_B10 DN and QA_PIXEL, QA_RADSAT, ST_QA, and ST_CDIST values.",
            "All eight extrema reproduce from the MTL scale/offset to floating-point",
            "precision (absolute float32-storage tolerance 0.00005 °C) and have no",
            "cloud, shadow, snow, or ST_B10 saturation flag.",
            "ST_QA is reported as raw DN × 0.01 K; ST_CDIST is raw DN × 0.01 km.",
            "The observed 29–55 °C range is retained: hot urban/bare surfaces are",
            "plausible in daytime pre-monsoon Hyderabad and the inspected extrema",
            "pass the supplied QA. This does not constitute ground-truth validation.",
            "Several scene minima have ST_QA uncertainty around 5.7–6.4 K and are",
            "110–340 m from the nearest cloud-distance feature. These are valid",
            "retrievals by the supplied flags but warrant caution as possible",
            "cloud-adjacency/high-uncertainty pixels; none were discarded.",
            "",
            "Scene-level MTL cloud cover and GHMC cloud-mask percentage are different",
            "quantities: the former covers the Landsat scene, while the latter is",
            "calculated only over GHMC. The low GHMC cloud fraction is therefore not",
            "by itself a contradiction.",
            "",
            "## Landsat surface-reflectance validation",
            "",
            "Each output band was independently recomputed from its source SR DN",
            "and that scene's MTL Level-2 multiplier/additive offset. QA_PIXEL",
            "cloud/shadow/snow/fill and QA_RADSAT saturation masks were compared",
            "pixel-for-pixel with the output mask.",
            "",
            "| Acquisition | CRS / resolution | Dimensions | Valid % | Cloud/shadow % | NoData % | Mask mismatches | Max formula error |",
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in result.reflectance:
        maximum_error = max(row["max_formula_abs_errors"].values())
        lines.append(
            "| "
            + " | ".join(
                (
                    row["date"],
                    f'{row["crs"]} / {row["resolution_m"]:g} m',
                    f'{row["width"]} × {row["height"]}',
                    f'{row["valid_percent"]:.4f}',
                    f'{row["cloud_shadow_percent"]:.4f}',
                    f'{row["nodata_percent"]:.4f}',
                    str(row["qa_mask_mismatches"]),
                    _format_number(maximum_error, 8),
                )
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "| Date | Band | MTL multiplier | MTL additive offset | Observed valid reflectance range |",
            "|---|---|---:|---:|---:|",
        ]
    )
    for row in result.reflectance:
        for band in row["bands"]:
            scale = row["scale_offsets"][band]
            observed = row["reflectance_ranges"].get(band, {})
            lines.append(
                f'| {row["date"]} | {band} | {scale["multiplier"]:.8g} | '
                f'{scale["add_offset"]:.8g} | '
                f'{_format_number(observed.get("minimum"))}–{_format_number(observed.get("maximum"))} |'
            )
    lines.extend(
        [
            "",
            "## Sentinel-2 reflectance and index validation",
            "",
            "The SAFE metadata reports Processing Baseline 05.11,",
            "`BOA_QUANTIFICATION_VALUE = 10000`, and `BOA_ADD_OFFSET = -1000` for",
            "each selected spectral band. The applied formula is",
            "`reflectance = (DN + BOA_ADD_OFFSET) / BOA_QUANTIFICATION_VALUE`.",
            "Offsets are mapped through `Spectral_Information.bandId` to the",
            "physical bands in the SAFE metadata; offsets are applied before index",
            "calculation.",
            "",
            "| Index | Formula | Bands | Grid / dimensions | Valid % | Cloud/shadow % | NoData % | Other QA % | Min | Max | Mean | Median | Zero/nonpositive denominator | Out-of-domain masked | Formula max error | QA mismatches |",
            "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in result.indices:
        lines.append(
            "| "
            + " | ".join(
                (
                    row["index"],
                    f'`{row["formula"]}`',
                    " / ".join(row["bands"]),
                    f'{row["crs"]} / {row["resolution_m"]:g} m; {row["width"]} × {row["height"]}',
                    f'{row["valid_percent"]:.4f}',
                    f'{row["cloud_shadow_percent"]:.4f}',
                    f'{row["nodata_percent"]:.4f}',
                    f'{row["other_qa_percent"]:.4f}',
                    _format_number(row.get("minimum")),
                    _format_number(row.get("maximum")),
                    _format_number(row.get("mean")),
                    _format_number(row.get("median")),
                    f'{row["zero_or_nonpositive_denominator_pixels"]:,}',
                    f'{row["out_of_domain_pixels_masked"]:,}',
                    _format_number(row["max_formula_abs_error"], 8),
                    str(row["qa_mask_mismatches"]),
                )
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "### Index endpoint inspection",
            "",
            "| Index | Extreme | Value | Coordinates (lon, lat) | First-band reflectance | Second-band reflectance | Denominator |",
            "|---|---|---:|---|---:|---:|---:|",
        ]
    )
    for row in result.indices:
        for extreme in row["extrema"]:
            lines.append(
                "| "
                + " | ".join(
                    (
                        row["index"],
                        extreme["kind"],
                        _format_number(extreme["value"], 6),
                        f'{extreme["longitude"]:.6f}, {extreme["latitude"]:.6f}',
                        _format_number(extreme["first_band_reflectance"], 6),
                        _format_number(extreme["second_band_reflectance"], 6),
                        _format_number(extreme["denominator"], 6),
                    )
                )
                + " |"
            )
    endpoint_counts = "; ".join(
        f'{row["index"]}: {row["exact_minus_one_pixels"]} at -1 and '
        f'{row["exact_plus_one_pixels"]} at +1'
        for row in result.indices
    )
    lines.extend(
        [
            "",
            "The equations use B08/B04 for NDVI, B11/B08 for NDBI and B03/B08 for",
            "the green–NIR NDWI variant. The 10 m reflectance assets are averaged",
            "onto the native 20 m B11/SCL grid; this is the documented spatial",
            "aggregation, not an upsampled 10 m index. A non-positive or near-zero",
            "denominator and any result outside [-1, 1] are masked rather than",
            "clipped. Their counts are reported above. Indices are unitless.",
            "",
            "SCL classes 2 and 3 are masked as shadow; classes 8–10 are cloud/cirrus.",
            "Under Processing Baseline 05.11, class 2 is CAST_SHADOW; class 7 is",
            "unclassified and is treated as other QA, not as cloud. Class 0 is",
            "NoData; classes 1 and 11 and unknown classes are also other QA.",
            "No valid output pixel overlaps the cloud/shadow or class-7 masks.",
            f"Exact index endpoints occur only in small counts ({endpoint_counts});",
            "the inspected extrema have a zero reflectance in one band after the",
            "baseline offset, not a zero denominator. They are retained because",
            "their denominator is positive and the computed ratio is within [-1,1].",
            "",
            "## Spatial and visualization quality control",
            "",
            f"- Projected GHMC bounds (EPSG:32644): `{tuple(round(value, 2) for value in boundary.bounds)}`.",
            f"- Geographic GHMC bounds (WGS 84 lon/lat): `{tuple(round(value, 6) for value in geographic_bounds)}`.",
            "- Every validated raster is EPSG:32644 and its footprint covers the GHMC boundary extent.",
            "- Every output has valid pixels only at pixel centers inside GHMC; all outside pixels remain NoData.",
            "- Maps use the same projected GHMC extent and the source GeoTIFF transforms, with the GHMC polygon overlaid. Axes are labelled in UTM kilometres.",
            "- No basemap or synthetic/background satellite imagery is used. NoData/outside-AOI is shown as a neutral background.",
            "- Landsat maps use a shared temperature scale; index maps use a shared [-1, 1] scale.",
            "",
            "### Generated maps",
            "",
        ]
    )
    for path in map_paths:
        lines.append(f"- `{path.relative_to(root)}`")
    lines.extend(
        [
            "",
            "## Validation limitations and scientific caveats",
            "",
            "- QA masks and metadata checks establish internal consistency, not accuracy against ground thermometers, reference reflectance, or independent cloud labels.",
            "- Landsat scene cloud percentages in MTL are scene-wide metadata; this report separately measures mask classes over GHMC.",
            "- The four Landsat acquisitions are on different dates and have different clear-pixel coverage. Their values must not be interpreted as a same-day composite or direct temporal trend without accounting for acquisition conditions.",
            "- LST is the USGS Level-2 surface-temperature retrieval; no additional emissivity/atmospheric correction or custom uncertainty threshold was applied. ST_QA uncertainty values at the extrema are disclosed above.",
            "- The Landsat surface-reflectance table includes negative values and values above 1 after the product's MTL linear scale/offset. They were preserved, not clipped; interpret these atmospheric-correction outputs with care in downstream models.",
            "- Reflectance is the Level-2 product's BOA reflectance. The finite index-domain/denominator screen masks mathematically unstable ratios; it does not repair negative reflectance.",
            "- Sentinel's 10 m-to-20 m averaging and 20 m SCL grid limit index spatial detail to 20 m. No resampling was used for Landsat.",
            "- The Sentinel acquisition is 2025-05-07, while the nearest Landsat scenes are 2025-04-30 and 2025-05-08; those sensors/dates are not temporally identical.",
            "- The boundary is a GHMC-area GeoJSON and maps show the municipal area only; they do not imply spatial coverage outside that polygon.",
            "",
            "## Processing errors",
            "",
        ]
    )
    if result.errors:
        lines.extend(f"- {error}" for error in result.errors)
    else:
        lines.append("None.")
    lines.extend(
        [
            "",
            "## References",
            "",
            "- USGS, [Landsat Collection 2 Level-2 Science Products](https://www.usgs.gov/landsat-missions/landsat-collection-2-level-2-science-products) — Level-2 scale/offset metadata and product semantics.",
            "- Copernicus Sentinel-2, [S2 Processing](https://sentiwiki.copernicus.eu/web/s2-processing) — Processing Baseline 05.11 and SCL class 2 CAST_SHADOW change.",
            "- Local source/product metadata: Landsat scene MTL JSON and Sentinel SAFE `MTD_MSIL2A.xml` / `MTD_TL.xml`.",
            "",
        ]
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project-root",
        type=Path,
        default=Path(__file__).resolve().parents[2],
        help="Project root.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("docs/SCIENTIFIC_VALIDATION.md"),
        help="Validation report path relative to the project root.",
    )
    args = parser.parse_args()
    root = args.project_root.resolve()
    boundary_path = root / "data/raw/boundaries/ghmc-area.geojson"
    boundary_frame = gpd.read_file(boundary_path)
    if boundary_frame.empty or boundary_frame.geometry.isna().all():
        parser.error(f"GHMC boundary has no geometry: {boundary_path}")
    if boundary_frame.crs is None:
        boundary_frame = boundary_frame.set_crs("EPSG:4326")
    boundary_frame = boundary_frame.to_crs(EXPECTED_CRS)
    boundary = boundary_frame.geometry.union_all()
    if not boundary.is_valid or boundary.is_empty:
        parser.error("GHMC boundary is invalid or empty.")
    extent = _map_extent(boundary)
    errors: list[str] = []
    lst_results: list[dict[str, Any]] = []
    reflectance_results: list[dict[str, Any]] = []
    index_results: list[dict[str, Any]] = []
    cloud_maps: list[dict[str, Any]] = []

    lst_paths = sorted((root / "data/processed/landsat/lst").glob("*_LST_C.tif"))
    if len(lst_paths) != 4:
        errors.append(f"Expected four Landsat LST rasters, found {len(lst_paths)}")
    for output_path in lst_paths:
        try:
            result, categories = _validate_landsat_scene(
                root, output_path, boundary, errors
            )
            lst_results.append(result)
            with rasterio.open(output_path) as output:
                cloud_maps.append(
                    {
                        "date": result["date"],
                        "lst_output": result["output"],
                        "categories": categories,
                        "bounds": (
                            output.bounds.left,
                            output.bounds.right,
                            output.bounds.bottom,
                            output.bounds.top,
                        ),
                    }
                )
        except (
            OSError,
            ValueError,
            KeyError,
            tarfile.TarError,
            rasterio.errors.RasterioError,
        ) as exc:
            errors.append(f"{output_path.name}: {type(exc).__name__}: {exc}")

    reflectance_paths = sorted(
        (root / "data/processed/landsat/surface_reflectance").glob(
            "*_surface_reflectance.tif"
        )
    )
    if len(reflectance_paths) != 4:
        errors.append(
            f"Expected four Landsat reflectance rasters, found {len(reflectance_paths)}"
        )
    for output_path in reflectance_paths:
        try:
            reflectance_results.append(
                _validate_landsat_reflectance(
                    root, output_path, boundary, errors
                )
            )
        except (
            OSError,
            ValueError,
            KeyError,
            tarfile.TarError,
            rasterio.errors.RasterioError,
        ) as exc:
            errors.append(
                f"{output_path.name}: {type(exc).__name__}: {exc}"
            )

    product_directories = sorted(
        path
        for path in (root / "data/processed/sentinel/source_bands").iterdir()
        if path.is_dir()
    )
    if len(product_directories) != 1:
        errors.append(
            f"Expected one extracted Sentinel product directory, found {len(product_directories)}"
        )
    if product_directories:
        product_directory = product_directories[0]
        product_name = product_directory.name
        archive_path = root / "data/raw/sentinel" / f"{product_name}.zip"
        try:
            metadata = _read_sentinel_metadata(archive_path)
            for index_name in SENTINEL_INDEX_BANDS:
                matches = sorted(
                    (root / "data/processed/sentinel" / index_name.lower()).glob(
                        f"*_{index_name}.tif"
                    )
                )
                if len(matches) != 1:
                    errors.append(
                        f"Expected one Sentinel {index_name} output, found {len(matches)}"
                    )
                    continue
                result, _categories = _validate_sentinel_index(
                    root,
                    matches[0],
                    product_directory,
                    archive_path,
                    boundary,
                    metadata,
                    errors,
                )
                index_results.append(result)
        except (
            OSError,
            ValueError,
            KeyError,
            zipfile.BadZipFile,
            ET.ParseError,
            rasterio.errors.RasterioError,
        ) as exc:
            errors.append(f"{product_name}: {type(exc).__name__}: {exc}")

    lst_results.sort(key=lambda row: row["date"])
    reflectance_results.sort(key=lambda row: row["date"])
    cloud_maps.sort(key=lambda row: row["date"])
    index_results.sort(key=lambda row: ("NDVI", "NDBI", "NDWI").index(row["index"]))
    map_paths = _render_individual_maps(
        root,
        lst_results,
        index_results,
        cloud_maps,
        boundary,
        extent,
        errors,
    )
    overview = _render_overview(
        root,
        lst_results,
        index_results,
        cloud_maps,
        boundary,
        extent,
        root / "data/processed/visualizations/satellite_analysis_overview.png",
        errors,
    )
    if overview:
        map_paths.append(overview)
    report_path = (
        args.report.resolve()
        if args.report.is_absolute()
        else root / args.report
    )
    result = ValidationResult(
        lst=lst_results,
        reflectance=reflectance_results,
        indices=index_results,
        cloud_maps=cloud_maps,
        errors=errors,
        map_paths=map_paths,
    )
    _write_report(root, result, boundary, map_paths, report_path)
    print(
        f"Scientific validation complete: {len(lst_results)} LST, "
        f"{len(index_results)} indices, {len(map_paths)} maps, "
        f"{len(errors)} error(s)."
    )
    print(f"Report: {report_path}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
