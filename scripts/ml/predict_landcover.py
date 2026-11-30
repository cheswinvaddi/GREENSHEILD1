"""Predict the five land-cover classes over valid GHMC Sentinel pixels."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import rasterio

from landcover_common import (
    CLASS_NAMES,
    FEATURE_NAMES,
    FEATURE_RASTER,
    MODEL_METADATA_PATH,
    MODEL_PATH,
    NODATA_FLOAT,
    PREDICTION_RASTER,
    write_raster_atomic,
)


def predict(*, chunk_size: int = 150_000, overwrite: bool = False) -> Path:
    if chunk_size < 1:
        raise ValueError("Prediction chunk size must be positive.")
    if PREDICTION_RASTER.exists() and not overwrite:
        raise FileExistsError(
            f"Output already exists: {PREDICTION_RASTER}; use --overwrite to replace it."
        )
    metadata = json.loads(MODEL_METADATA_PATH.read_text(encoding="utf-8"))
    if tuple(metadata.get("feature_names", ())) != FEATURE_NAMES:
        raise ValueError("Model feature names do not match the prepared raster.")
    model = joblib.load(MODEL_PATH)
    if tuple(int(value) for value in model.classes_) != tuple(CLASS_NAMES):
        raise ValueError(f"Model classes are not the five expected classes: {model.classes_}")

    with rasterio.open(FEATURE_RASTER) as features:
        stack = features.read().astype(np.float32, copy=False)
        valid = np.all(
            np.isfinite(stack) & (stack != NODATA_FLOAT),
            axis=0,
        )
        if not valid.any():
            raise ValueError("Feature raster has no valid pixels to classify.")
        flat = stack.reshape(stack.shape[0], -1)
        positions = np.flatnonzero(valid)
        output = np.zeros(valid.size, dtype=np.uint8)
        for start in range(0, positions.size, chunk_size):
            batch_positions = positions[start : start + chunk_size]
            batch = flat[:, batch_positions].T
            output[batch_positions] = model.predict(batch).astype(np.uint8)
        output = output.reshape(features.height, features.width)
        write_raster_atomic(
            PREDICTION_RASTER,
            output,
            crs=features.crs,
            transform=features.transform,
            nodata=0,
            descriptions=("land_cover_class",),
            tags={
                "source": "Sentinel-2B L2A 2025-05-07",
                "model": MODEL_PATH.name,
                "classes": json.dumps(
                    {str(key): value for key, value in CLASS_NAMES.items()}
                ),
                "crs": "EPSG:32644",
                "pixel_size": "20 m",
                "nodata": "0 outside GHMC and at invalid/cloud-masked feature pixels",
                "reference_training_labels": "ESA WorldCover 2021 v200; 4-year temporal offset",
            },
            overwrite=overwrite,
        )
    print(
        f"Predicted {np.count_nonzero(output):,} valid GHMC pixels to "
        f"{PREDICTION_RASTER}."
    )
    return PREDICTION_RASTER


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunk-size", type=int, default=150_000)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    predict(chunk_size=args.chunk_size, overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
