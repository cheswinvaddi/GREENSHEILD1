"""Prepare aligned 20 m Sentinel-2 features and WorldCover reference labels."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.warp import reproject

from landcover_common import (
    CLASS_NAMES,
    FEATURE_NAMES,
    FEATURE_RASTER,
    NODATA_FLOAT,
    OUTPUT_DIR,
    REFERENCE_RASTER,
    ROOT,
    WORLD_COVER_RASTER,
    assert_same_grid,
    reclassify_worldcover,
    write_raster_atomic,
)

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts/preprocessing"))

from scripts.preprocessing.process_sentinel import (
    _find_source_paths,
    _read_reflectance_parameters,
    _resample_to_reference_window,
)


INDEX_NAMES = ("NDVI", "NDBI", "NDWI")
SCL_CLEAR_CLASSES = (4, 5, 6)


def discover_product() -> tuple[Path, Path]:
    directories = sorted(
        path
        for path in (ROOT / "data/processed/sentinel/source_bands").glob("*")
        if path.is_dir()
    )
    if len(directories) != 1:
        raise FileNotFoundError(
            "Expected exactly one extracted Sentinel product under "
            "data/processed/sentinel/source_bands."
        )
    product_directory = directories[0]
    archive_path = ROOT / "data/raw/sentinel" / f"{product_directory.name}.zip"
    if not archive_path.is_file():
        raise FileNotFoundError(f"Sentinel SAFE archive not found: {archive_path}")
    return product_directory, archive_path


def _read_clipped_index(path: Path, reference: rasterio.io.DatasetReader) -> np.ndarray:
    with rasterio.open(path) as dataset:
        assert_same_grid(reference, dataset)
        values = dataset.read(1).astype(np.float32, copy=False)
        valid = np.isfinite(values)
        if dataset.nodata is not None:
            valid &= values != dataset.nodata
        values[~valid] = np.nan
        return values


def prepare(*, overwrite: bool = False) -> tuple[Path, Path]:
    if not WORLD_COVER_RASTER.is_file():
        raise FileNotFoundError(
            f"WorldCover reference tile is missing: {WORLD_COVER_RASTER}. "
            "Run scripts/ml/download_worldcover.py first."
        )

    product_directory, archive_path = discover_product()
    source_paths = _find_source_paths(product_directory)
    quantification, offsets, acquisition_date = _read_reflectance_parameters(
        archive_path
    )
    index_paths = {
        index: next(
            (ROOT / "data/processed/sentinel" / index.lower()).glob(
                f"*_{index}.tif"
            ),
            None,
        )
        for index in INDEX_NAMES
    }
    missing_indices = [name for name, path in index_paths.items() if path is None]
    if missing_indices:
        raise FileNotFoundError(f"Missing processed Sentinel indices: {missing_indices}")

    for output_path in (FEATURE_RASTER, REFERENCE_RASTER):
        if output_path.exists() and not overwrite:
            raise FileExistsError(
                f"Output already exists: {output_path}; use --overwrite to replace it."
            )
    metadata_path = OUTPUT_DIR / "feature_metadata.json"
    if metadata_path.exists() and not overwrite:
        raise FileExistsError(
            f"Output already exists: {metadata_path}; use --overwrite to replace it."
        )

    with rasterio.open(index_paths["NDVI"]) as reference:
        if reference.crs is None or reference.crs.to_epsg() != 32644:
            raise ValueError(f"Expected Sentinel index grid in EPSG:32644, got {reference.crs}")
        height, width = reference.height, reference.width
        transform, crs = reference.transform, reference.crs
        resolution = [float(value) for value in reference.res]
        feature_bands: list[np.ndarray] = []
        feature_valid = np.ones((height, width), dtype=bool)

        with rasterio.open(source_paths["B11"]) as b11:
            if b11.crs != crs:
                raise ValueError(f"B11 CRS differs from processed indices: {b11.crs}")
            b11_values = _resample_to_reference_window(
                b11,
                shape=(height, width),
                transform=transform,
                crs=crs,
            )
            b11_values = (b11_values + offsets["B11"]) / quantification
            feature_bands.append(b11_values)
            feature_valid &= np.isfinite(b11_values)

        spectral: dict[str, np.ndarray] = {}
        for band in ("B02", "B03", "B04", "B08"):
            with rasterio.open(source_paths[band]) as source:
                values = _resample_to_reference_window(
                    source,
                    shape=(height, width),
                    transform=transform,
                    crs=crs,
                )
            values = (values + offsets[band]) / quantification
            spectral[band] = values
            feature_valid &= np.isfinite(values)

        ordered_features = [
            spectral["B02"],
            spectral["B03"],
            spectral["B04"],
            spectral["B08"],
            feature_bands[0],
        ]
        for index_name in INDEX_NAMES:
            values = _read_clipped_index(index_paths[index_name], reference)
            ordered_features.append(values)
            feature_valid &= np.isfinite(values)

        feature_stack = np.stack(ordered_features).astype(np.float32, copy=False)
        scl_values = np.zeros((height, width), dtype=np.uint8)
        with rasterio.open(source_paths["SCL"]) as scl:
            reproject(
                source=rasterio.band(scl, 1),
                destination=scl_values,
                src_transform=scl.transform,
                src_crs=scl.crs,
                src_nodata=0,
                dst_transform=transform,
                dst_crs=crs,
                dst_nodata=0,
                resampling=Resampling.nearest,
                init_dest_nodata=True,
            )

        boundary = gpd.read_file(ROOT / "data/raw/boundaries/ghmc-area.geojson")
        if boundary.empty or boundary.geometry.isna().all():
            raise ValueError("GHMC boundary is empty or has no geometry.")
        if boundary.crs is None:
            boundary = boundary.set_crs("EPSG:4326")
        boundary = boundary.to_crs(crs)
        geometry = boundary.geometry.union_all()
        if geometry.is_empty or not geometry.is_valid:
            raise ValueError("GHMC boundary is empty or invalid after projection.")
        inside = geometry_mask(
            [geometry],
            out_shape=(height, width),
            transform=transform,
            invert=True,
            all_touched=False,
        )
        feature_valid &= inside & np.isin(scl_values, SCL_CLEAR_CLASSES)
        feature_valid &= np.all(np.isfinite(feature_stack), axis=0)
        feature_stack[:, ~feature_valid] = NODATA_FLOAT

    with rasterio.open(WORLD_COVER_RASTER) as source:
        if source.crs is None or source.crs.to_epsg() != 4326:
            raise ValueError(f"Expected WorldCover in EPSG:4326, got {source.crs}")
        raw_labels = np.zeros((height, width), dtype=np.uint8)
        reproject(
            source=rasterio.band(source, 1),
            destination=raw_labels,
            src_transform=source.transform,
            src_crs=source.crs,
            src_nodata=source.nodata if source.nodata is not None else 0,
            dst_transform=transform,
            dst_crs=crs,
            dst_nodata=0,
            resampling=Resampling.nearest,
            init_dest_nodata=True,
        )
    labels = reclassify_worldcover(raw_labels)
    labels[~inside] = 0
    if not np.any(feature_valid):
        raise ValueError("No clear, valid Sentinel feature pixels remain inside GHMC.")
    if not np.any(labels > 0):
        raise ValueError("WorldCover tile produced no mapped labels inside GHMC.")

    write_raster_atomic(
        FEATURE_RASTER,
        feature_stack,
        crs=crs,
        transform=transform,
        nodata=NODATA_FLOAT,
        descriptions=FEATURE_NAMES,
        tags={
            "source": "Sentinel-2B L2A, 2025-05-07",
            "feature_names": ", ".join(FEATURE_NAMES),
            "spectral_reflectance": "(DN + BOA_ADD_OFFSET) / BOA_QUANTIFICATION_VALUE",
            "reflectance_quantification": str(quantification),
            "indices": "validated GHMC-clipped NDVI, NDBI, and NDWI from the same Sentinel acquisition",
            "pixel_size": "20 m",
            "mask": "GHMC pixel centers; valid spectral/index inputs; SCL clear land/water classes 4, 5, 6",
            "nodata": str(NODATA_FLOAT),
        },
        overwrite=overwrite,
    )
    write_raster_atomic(
        REFERENCE_RASTER,
        labels,
        crs=crs,
        transform=transform,
        nodata=0,
        descriptions=("WorldCover_2021_project_classes",),
        tags={
            "source": WORLD_COVER_RASTER.name,
            "source_year": "2021",
            "source_resolution": "10 m",
            "alignment": "nearest-neighbor reprojection to Sentinel-2 20 m EPSG:32644 grid",
            "class_mapping": json.dumps(
                {CLASS_NAMES[key]: value for key, value in {
                    1: "ESA 50",
                    2: "ESA 10,20,30,90,95,100",
                    3: "ESA 80",
                    4: "ESA 60",
                    5: "ESA 40",
                }.items()}
            ),
            "license": "CC BY 4.0",
            "nodata": "0 (unmapped class or outside GHMC)",
        },
        overwrite=overwrite,
    )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    metadata = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "sentinel_acquisition_date": acquisition_date,
        "sentinel_product": product_directory.name,
        "crs": crs.to_string(),
        "resolution_m": resolution,
        "dimensions": [width, height],
        "feature_names": list(FEATURE_NAMES),
        "feature_valid_pixels": int(np.count_nonzero(feature_valid)),
        "worldcover_label_pixels": int(np.count_nonzero(labels)),
        "worldcover_reference_year": 2021,
        "reference_image_year_gap": 4,
        "class_names": CLASS_NAMES,
        "worldcover_class_mapping": {
            "Built-up": [50],
            "Vegetation": [10, 20, 30, 90, 95, 100],
            "Water": [80],
            "Bare land": [60],
            "Agricultural land": [40],
        },
        "worldcover_resampling": "nearest neighbor from 10 m EPSG:4326 to the 20 m Sentinel grid",
        "limitations": [
            "WorldCover 2021 labels predate Sentinel-2 2025 features by four years.",
            "Land-cover changes during the interval can cause label disagreement.",
            "ESA WorldCover classes 60 and 40 are broad bare/sparse-vegetation and cropland categories.",
            "The 2021 map is a reference product, not contemporaneous ground truth.",
        ],
    }
    temporary_path = metadata_path.with_name(f".{metadata_path.name}.tmp")
    temporary_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    temporary_path.replace(metadata_path)
    print(
        f"Prepared {len(FEATURE_NAMES)} features and WorldCover labels on "
        f"{crs} 20 m grid ({width} x {height}). "
        f"Clear feature pixels: {np.count_nonzero(feature_valid):,}; "
        f"reference-labelled pixels: {np.count_nonzero(labels):,}."
    )
    return FEATURE_RASTER, REFERENCE_RASTER


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    prepare(overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
