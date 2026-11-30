"""Landsat Collection 2 Level-2 masking, scaling, and GHMC clipping."""

from __future__ import annotations

import json
import tarfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import numpy as np
import rasterio

from processing_common import (
    PreprocessingError,
    assert_same_grid,
    classify_quality,
    clipped_window_and_mask,
    load_ghmc_boundary,
    project_ghmc_boundary,
    quality_record,
    read_band_window,
    write_float_raster,
)


LANDSAT_SR_BANDS = ("SR_B2", "SR_B3", "SR_B4", "SR_B5", "SR_B6")
LANDSAT_REQUIRED_BANDS = (
    "ST_B10",
    "ST_QA",
    "ST_CDIST",
    *LANDSAT_SR_BANDS,
    "QA_PIXEL",
    "QA_RADSAT",
)

QA_FILL = 1 << 0
QA_CLOUD_SHADOW_CIRRUS = (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4)
QA_SNOW = 1 << 5
RADSAT_ST_B10 = 1 << 8
RADSAT_SR_BANDS = sum(1 << (int(band[-1]) - 1) for band in LANDSAT_SR_BANDS)


def _read_product_parameters(archive_path: Path) -> dict[str, Any]:
    with tarfile.open(archive_path, mode="r:*") as archive:
        expected = f"{archive_path.stem}_MTL.json"
        matches = [
            member
            for member in archive.getmembers()
            if Path(member.name).name == expected and member.isfile()
        ]
        if len(matches) != 1:
            raise PreprocessingError(
                f"Expected one {expected} in {archive_path}, found {len(matches)}"
            )
        stream = archive.extractfile(matches[0])
        if stream is None:
            raise PreprocessingError(f"Unable to read {expected} from {archive_path}")
        with stream:
            metadata = json.load(stream)

    try:
        product = metadata["LANDSAT_METADATA_FILE"]
        sr_parameters = product["LEVEL2_SURFACE_REFLECTANCE_PARAMETERS"]
        st_parameters = product["LEVEL2_SURFACE_TEMPERATURE_PARAMETERS"]
        reflectance = {
            band: (
                float(sr_parameters[f"REFLECTANCE_MULT_BAND_{band[-1]}"]),
                float(sr_parameters[f"REFLECTANCE_ADD_BAND_{band[-1]}"]),
            )
            for band in LANDSAT_SR_BANDS
        }
        temperature = (
            float(st_parameters["TEMPERATURE_MULT_BAND_ST_B10"]),
            float(st_parameters["TEMPERATURE_ADD_BAND_ST_B10"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise PreprocessingError(
            f"Missing or invalid Level-2 scale/offset values in {archive_path}"
        ) from exc

    if any(not np.isfinite(value) for pair in reflectance.values() for value in pair):
        raise PreprocessingError(f"Non-finite reflectance scale/offset in {archive_path}")
    if any(not np.isfinite(value) for value in temperature):
        raise PreprocessingError(f"Non-finite temperature scale/offset in {archive_path}")
    return {"reflectance": reflectance, "temperature": temperature}


def _qa_flags(qa_pixel: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    cloud_confidence = (qa_pixel >> 8) & 0b11
    shadow_confidence = (qa_pixel >> 10) & 0b11
    snow_confidence = (qa_pixel >> 12) & 0b11
    cirrus_confidence = (qa_pixel >> 14) & 0b11
    cloud = (qa_pixel & QA_CLOUD_SHADOW_CIRRUS) != 0
    cloud |= cloud_confidence >= 2
    cloud |= shadow_confidence >= 2
    cloud |= cirrus_confidence >= 2
    snow = (qa_pixel & QA_SNOW) != 0
    snow |= snow_confidence >= 2
    return cloud, snow


def process_landsat_scene(
    scene_directory: Path,
    *,
    root: Path,
    boundary,
    overwrite: bool,
) -> list[dict[str, Any]]:
    scene = scene_directory.name
    paths = {
        band: scene_directory / f"{scene}_{band}.TIF"
        for band in LANDSAT_REQUIRED_BANDS
    }
    missing = [str(path) for path in paths.values() if not path.is_file()]
    if missing:
        raise PreprocessingError("Missing extracted Landsat raster(s): " + ", ".join(missing))

    archive_path = root / "data/raw/landsat" / f"{scene}.tar"
    if not archive_path.is_file():
        raise PreprocessingError(f"Source Landsat archive is missing: {archive_path}")
    parameters = _read_product_parameters(archive_path)
    acquisition_date = scene.split("_")[3]
    output_records: list[dict[str, Any]] = []

    with ExitStack() as stack:
        datasets = {
            band: stack.enter_context(rasterio.open(path))
            for band, path in paths.items()
        }
        reference = datasets["ST_B10"]
        geometry = project_ghmc_boundary(boundary, reference.crs)
        for band, dataset in datasets.items():
            assert_same_grid(reference, dataset, band)
        window, inside = clipped_window_and_mask(reference, geometry)
        window_transform = reference.window_transform(window)
        shape = inside.shape

        arrays: dict[str, np.ndarray] = {}
        source_masks: dict[str, np.ndarray] = {}
        for band, dataset in datasets.items():
            arrays[band], source_masks[band] = read_band_window(dataset, window)

        qa_pixel = arrays["QA_PIXEL"].astype(np.uint16, copy=False)
        qa_radsat = arrays["QA_RADSAT"].astype(np.uint16, copy=False)
        cloud_flag, snow_flag = _qa_flags(qa_pixel)
        fill_flag = (qa_pixel & QA_FILL) != 0
        qa_valid = source_masks["QA_PIXEL"] & source_masks["QA_RADSAT"] & ~fill_flag

        lst_source_valid = (
            source_masks["ST_B10"]
            & source_masks["ST_QA"]
            & source_masks["ST_CDIST"]
            & qa_valid
            & (arrays["ST_B10"] != 0)
        )
        lst_categories, lst_valid = classify_quality(
            inside,
            lst_source_valid,
            cloud_flag,
            (qa_radsat & RADSAT_ST_B10) != 0,
            snow_flag,
        )
        temperature_multiplier, temperature_offset = parameters["temperature"]
        lst_celsius = np.full(shape, -9999.0, dtype=np.float32)
        lst_celsius[lst_valid] = (
            arrays["ST_B10"][lst_valid].astype(np.float32)
            * temperature_multiplier
            + temperature_offset
            - 273.15
        )
        lst_path = (
            root
            / "data/processed/landsat/lst"
            / f"{scene}_LST_C.tif"
        )
        write_float_raster(
            output_path=lst_path,
            values=lst_celsius,
            crs=reference.crs,
            transform=window_transform,
            band_names=("LST_Celsius",),
            tags={
                "source_archive": archive_path.name,
                "acquisition_date": acquisition_date,
                "temperature_multiplier": str(temperature_multiplier),
                "temperature_add_offset_kelvin": str(temperature_offset),
                "temperature_output_unit": "degrees_Celsius",
                "qa_pixel_mask": "fill, dilated cloud, cirrus, cloud, cloud shadow; medium/high confidence",
                "qa_radsat_mask": "ST_B10 saturation bit 8",
                "clip": "GHMC; pixel-center inclusion",
            },
            overwrite=overwrite,
        )
        output_records.append(
            quality_record(
                product="Landsat surface temperature (C)",
                source=archive_path.name,
                output_path=lst_path,
                root=root,
                reference=reference,
                window=window,
                inside=inside,
                categories=lst_categories,
            )
        )

        sr_source_valid = qa_valid.copy()
        for band in LANDSAT_SR_BANDS:
            sr_source_valid &= source_masks[band] & (arrays[band] != 0)
        sr_categories, sr_valid = classify_quality(
            inside,
            sr_source_valid,
            cloud_flag,
            (qa_radsat & RADSAT_SR_BANDS) != 0,
            snow_flag,
        )
        sr_stack = np.full((len(LANDSAT_SR_BANDS), *shape), -9999.0, dtype=np.float32)
        for index, band in enumerate(LANDSAT_SR_BANDS):
            multiplier, offset = parameters["reflectance"][band]
            sr_stack[index, sr_valid] = (
                arrays[band][sr_valid].astype(np.float32) * multiplier + offset
            )
        sr_path = (
            root
            / "data/processed/landsat/surface_reflectance"
            / f"{scene}_surface_reflectance.tif"
        )
        write_float_raster(
            output_path=sr_path,
            values=sr_stack,
            crs=reference.crs,
            transform=window_transform,
            band_names=LANDSAT_SR_BANDS,
            tags={
                "source_archive": archive_path.name,
                "acquisition_date": acquisition_date,
                "reflectance_scale_and_offset": json.dumps(parameters["reflectance"]),
                "qa_pixel_mask": "fill, dilated cloud, cirrus, cloud, cloud shadow; medium/high confidence",
                "qa_radsat_mask": "saturation bits for SR_B2 through SR_B6",
                "clip": "GHMC; pixel-center inclusion",
            },
            overwrite=overwrite,
        )
        output_records.append(
            quality_record(
                product="Landsat surface reflectance (bands 2-6)",
                source=archive_path.name,
                output_path=sr_path,
                root=root,
                reference=reference,
                window=window,
                inside=inside,
                categories=sr_categories,
            )
        )
    return output_records


def discover_landsat_scenes(root: Path) -> list[Path]:
    source_root = root / "data/processed/landsat/source_bands"
    return sorted(path for path in source_root.iterdir() if path.is_dir()) if source_root.exists() else []
