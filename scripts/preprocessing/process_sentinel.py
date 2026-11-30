"""Sentinel-2 L2A cloud masking, index generation, and GHMC clipping."""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject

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


SENTINEL_BANDS = {
    "B02": "10m",
    "B03": "10m",
    "B04": "10m",
    "B08": "10m",
    "B11": "20m",
    "SCL": "20m",
}
SCL_CLOUD_CLASSES = (2, 3, 8, 9, 10)
SCL_OTHER_CLASSES = (1, 7, 11)
SCL_KNOWN_CLASSES = tuple(range(12))


def _read_reflectance_parameters(
    archive_path: Path,
) -> tuple[float, dict[str, float], str]:
    with zipfile.ZipFile(archive_path) as archive:
        metadata_names = [
            name for name in archive.namelist() if name.endswith("MTD_MSIL2A.xml")
        ]
        if len(metadata_names) != 1:
            raise PreprocessingError(
                f"Expected one MTD_MSIL2A.xml in {archive_path}, found {len(metadata_names)}"
            )
        root = ET.fromstring(archive.read(metadata_names[0]))

    def local_name(element: ET.Element) -> str:
        return element.tag.rsplit("}", 1)[-1]

    quantification_values = [
        float(element.text)
        for element in root.iter()
        if local_name(element) == "BOA_QUANTIFICATION_VALUE" and element.text
    ]
    if len(quantification_values) != 1 or quantification_values[0] <= 0:
        raise PreprocessingError(
            f"Missing or invalid BOA_QUANTIFICATION_VALUE in {archive_path}"
        )
    start_times = [
        element.text
        for element in root.iter()
        if local_name(element) == "PRODUCT_START_TIME" and element.text
    ]
    if len(start_times) != 1:
        raise PreprocessingError(f"Missing PRODUCT_START_TIME in {archive_path}")
    acquisition_date = datetime.fromisoformat(
        start_times[0].replace("Z", "+00:00")
    ).date().isoformat()

    band_ids: dict[str, int] = {}
    offset_by_id: dict[int, float] = {}
    for element in root.iter():
        name = local_name(element)
        if name == "Spectral_Information":
            physical_band = element.attrib.get("physicalBand")
            band_id = element.attrib.get("bandId")
            if physical_band and band_id:
                band_ids[physical_band] = int(band_id)
        elif name == "BOA_ADD_OFFSET":
            band_id = element.attrib.get("band_id")
            if band_id is not None and element.text:
                offset_by_id[int(band_id)] = float(element.text)

    offsets: dict[str, float] = {}
    for file_band in ("B02", "B03", "B04", "B08", "B11"):
        physical_band = f"B{int(file_band[1:])}"
        band_id = band_ids.get(physical_band)
        if band_id is None or band_id not in offset_by_id:
            raise PreprocessingError(
                f"Missing BOA_ADD_OFFSET mapping for {file_band} in {archive_path}"
            )
        offsets[file_band] = offset_by_id[band_id]
    return quantification_values[0], offsets, acquisition_date


def _find_source_paths(product_directory: Path) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    for band, resolution in SENTINEL_BANDS.items():
        matches = sorted(product_directory.glob(f"*_{band}_{resolution}.jp2"))
        if len(matches) != 1:
            raise PreprocessingError(
                f"Expected one {band} at {resolution} in {product_directory}, "
                f"found {len(matches)}"
            )
        paths[band] = matches[0]
    return paths


def _resample_to_reference_window(
    source: rasterio.io.DatasetReader,
    *,
    shape: tuple[int, int],
    transform: rasterio.Affine,
    crs: rasterio.crs.CRS,
) -> np.ndarray:
    if source.crs != crs:
        raise PreprocessingError(
            f"Cannot align {source.name}: source CRS {source.crs} differs from {crs}"
        )
    destination = np.full(shape, np.nan, dtype=np.float32)
    reproject(
        source=rasterio.band(source, 1),
        destination=destination,
        src_transform=source.transform,
        src_crs=source.crs,
        src_nodata=0,
        dst_transform=transform,
        dst_crs=crs,
        dst_nodata=np.nan,
        resampling=Resampling.average,
        init_dest_nodata=True,
    )
    return destination


def process_sentinel_product(
    product_directory: Path,
    *,
    root: Path,
    boundary,
    overwrite: bool,
) -> list[dict[str, Any]]:
    product = product_directory.name
    paths = _find_source_paths(product_directory)
    archive_path = root / "data/raw/sentinel" / f"{product}.zip"
    if not archive_path.is_file():
        raise PreprocessingError(f"Source Sentinel archive is missing: {archive_path}")
    quantification, offsets, acquisition_date = _read_reflectance_parameters(archive_path)

    output_records: list[dict[str, Any]] = []
    with ExitStack() as stack:
        datasets = {
            band: stack.enter_context(rasterio.open(path))
            for band, path in paths.items()
        }
        reference = datasets["B11"]
        scl_dataset = datasets["SCL"]
        assert_same_grid(reference, scl_dataset, "SCL")
        geometry = project_ghmc_boundary(boundary, reference.crs)
        window, inside = clipped_window_and_mask(reference, geometry)
        window_transform = reference.window_transform(window)
        shape = inside.shape

        b11_dn, b11_valid = read_band_window(reference, window)
        scl, scl_source_valid = read_band_window(scl_dataset, window)
        scaled_dn: dict[str, np.ndarray] = {
            "B11": b11_dn.astype(np.float32, copy=False)
        }
        source_valid_by_band: dict[str, np.ndarray] = {
            "B11": b11_valid & (b11_dn != 0)
        }
        for band in ("B02", "B03", "B04", "B08"):
            resampled = _resample_to_reference_window(
                datasets[band],
                shape=shape,
                transform=window_transform,
                crs=reference.crs,
            )
            scaled_dn[band] = resampled
            source_valid_by_band[band] = np.isfinite(resampled)

        reflectance = {
            band: (scaled_dn[band] + offsets[band]) / quantification
            for band in ("B02", "B03", "B04", "B08", "B11")
        }
        scl_values = scl.astype(np.uint8, copy=False)
        scl_nodata = (scl_values == 0) | ~scl_source_valid
        cloud_flag = np.isin(scl_values, SCL_CLOUD_CLASSES)
        other_scl_flag = np.isin(scl_values, SCL_OTHER_CLASSES) | ~np.isin(
            scl_values, SCL_KNOWN_CLASSES
        )
        index_inputs = {
            "NDVI": ("B08", "B04", "(B08 - B04) / (B08 + B04)"),
            "NDBI": ("B11", "B08", "(B11 - B08) / (B11 + B08)"),
            "NDWI": ("B03", "B08", "(B03 - B08) / (B03 + B08)"),
        }
        for index_name, (first_band, second_band, formula) in index_inputs.items():
            if index_name == "NDVI":
                numerator = reflectance["B08"] - reflectance["B04"]
                denominator = reflectance["B08"] + reflectance["B04"]
            elif index_name == "NDBI":
                numerator = reflectance["B11"] - reflectance["B08"]
                denominator = reflectance["B11"] + reflectance["B08"]
            else:
                numerator = reflectance["B03"] - reflectance["B08"]
                denominator = reflectance["B03"] + reflectance["B08"]

            input_valid = (
                source_valid_by_band[first_band]
                & source_valid_by_band[second_band]
                & scl_source_valid
            )
            denominator_valid = np.isfinite(denominator) & (denominator > 1e-8)
            candidate_index = np.full(shape, np.nan, dtype=np.float32)
            np.divide(
                numerator,
                denominator,
                out=candidate_index,
                where=denominator_valid,
            )
            index_domain_valid = (
                np.isfinite(candidate_index)
                & (candidate_index >= -1.0)
                & (candidate_index <= 1.0)
            )
            source_valid = input_valid & ~scl_nodata
            other_qa_flag_for_index = other_scl_flag | ~index_domain_valid
            categories, valid = classify_quality(
                inside,
                source_valid,
                cloud_flag,
                np.zeros(shape, dtype=bool),
                other_qa_flag_for_index,
            )
            index_values = np.full(shape, -9999.0, dtype=np.float32)
            index_values[valid] = candidate_index[valid]

            output_path = (
                root
                / "data/processed/sentinel"
                / index_name.lower()
                / f"{product}_{index_name}.tif"
            )
            write_float_raster(
                output_path=output_path,
                values=index_values,
                crs=reference.crs,
                transform=window_transform,
                band_names=(index_name,),
                tags={
                    "source_archive": archive_path.name,
                    "acquisition_date": acquisition_date,
                    "reflectance_formula": "(DN + BOA_ADD_OFFSET) / BOA_QUANTIFICATION_VALUE",
                    "boa_quantification_value": str(quantification),
                    "boa_add_offsets": str(
                        {
                            first_band: offsets[first_band],
                            second_band: offsets[second_band],
                        }
                    ),
                    "index_formula": formula,
                    "index_domain": "positive denominator and result in [-1,1]; invalid values masked, not clipped",
                    "scl_mask": "0 NoData; 2-3 shadow; 8-10 cloud/cirrus; 1 defective; 7 unclassified; 11 snow",
                    "resampling": "10 m reflectance bands averaged to the native 20 m B11/SCL grid",
                    "clip": "GHMC; pixel-center inclusion",
                },
                overwrite=overwrite,
            )
            output_records.append(
                quality_record(
                    product=f"Sentinel-2 {index_name}",
                    source=archive_path.name,
                    output_path=output_path,
                    root=root,
                    reference=reference,
                    window=window,
                    inside=inside,
                    categories=categories,
                )
            )
    return output_records


def discover_sentinel_products(root: Path) -> list[Path]:
    source_root = root / "data/processed/sentinel/source_bands"
    return sorted(path for path in source_root.iterdir() if path.is_dir()) if source_root.exists() else []
