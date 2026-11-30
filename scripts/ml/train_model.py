"""Train a spatially blocked Random Forest from Sentinel and WorldCover rasters."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

import joblib
import numpy as np
import rasterio
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GroupShuffleSplit

from landcover_common import (
    CLASS_IDS,
    CLASS_NAMES,
    FEATURE_NAMES,
    FEATURE_RASTER,
    MODEL_METADATA_PATH,
    MODEL_PATH,
    NODATA_FLOAT,
    REFERENCE_RASTER,
    SPLIT_RASTER,
    spatial_block_ids,
    write_raster_atomic,
    write_text_atomic,
)


def create_spatial_split(
    feature_grid: rasterio.io.DatasetReader,
    feature_stack: np.ndarray,
    labels: np.ndarray,
    *,
    block_size_m: int,
    validation_fraction: float,
    random_state: int,
    maximum_attempts: int = 100,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int, list[int]]:
    height, width = labels.shape
    feature_valid = np.all(
        np.isfinite(feature_stack) & (feature_stack != NODATA_FLOAT), axis=0
    )
    labeled = feature_valid & np.isin(labels, CLASS_IDS)
    positions = np.flatnonzero(labeled)
    if positions.size == 0:
        raise ValueError("No valid Sentinel feature pixels have reference labels.")

    rows, cols = np.unravel_index(positions, (height, width))
    pixel_groups = spatial_block_ids(
        feature_grid.transform, rows, cols, block_size_m
    )
    group_count = int(pixel_groups.max()) + 1
    unique_groups = np.arange(group_count, dtype=np.int32)
    truth = labels.ravel()[positions]
    chosen_train: np.ndarray | None = None
    chosen_validation: np.ndarray | None = None
    chosen_training_groups: np.ndarray | None = None
    chosen_validation_groups: np.ndarray | None = None
    chosen_seed = random_state
    for attempt in range(maximum_attempts):
        seed = random_state + attempt
        _, validation_group_indices = next(
            GroupShuffleSplit(
                n_splits=1,
                test_size=validation_fraction,
                random_state=seed,
            ).split(unique_groups, groups=unique_groups)
        )
        validation_group_mask = np.zeros(group_count, dtype=bool)
        validation_group_mask[validation_group_indices] = True
        validation_mask = validation_group_mask[pixel_groups]
        training_mask = ~validation_mask
        training_counts = np.bincount(
            truth[training_mask], minlength=max(CLASS_IDS) + 1
        )
        validation_counts = np.bincount(
            truth[validation_mask], minlength=max(CLASS_IDS) + 1
        )
        if all(training_counts[class_id] > 0 for class_id in CLASS_IDS) and all(
            validation_counts[class_id] > 0 for class_id in CLASS_IDS
        ):
            chosen_train = positions[training_mask]
            chosen_validation = positions[validation_mask]
            chosen_training_groups = np.unique(pixel_groups[training_mask])
            chosen_validation_groups = np.unique(pixel_groups[validation_mask])
            chosen_seed = seed
            break
    if (
        chosen_train is None
        or chosen_validation is None
        or chosen_training_groups is None
        or chosen_validation_groups is None
    ):
        raise ValueError(
            "Could not create disjoint spatial train/validation blocks containing "
            "all five classes. Inspect label coverage or adjust block size and "
            "validation fraction."
        )

    split = np.zeros((height, width), dtype=np.uint8)
    split.ravel()[chosen_train] = 1
    split.ravel()[chosen_validation] = 2
    train_groups = set(chosen_training_groups.tolist())
    validation_groups = set(chosen_validation_groups.tolist())
    if train_groups & validation_groups:
        raise AssertionError("Training and validation pixels share a spatial block.")

    return split, chosen_train, chosen_validation, chosen_seed, sorted(validation_groups)


def train(
    *,
    block_size_m: int = 1000,
    validation_fraction: float = 0.25,
    random_state: int = 42,
    samples_per_class: int = 5000,
    overwrite: bool = False,
) -> Path:
    if not 0.1 <= validation_fraction <= 0.5:
        raise ValueError("Validation fraction must be between 0.1 and 0.5.")
    if samples_per_class < 1:
        raise ValueError("Samples per class must be positive.")
    for output_path in (MODEL_PATH, MODEL_METADATA_PATH, SPLIT_RASTER):
        if output_path.exists() and not overwrite:
            raise FileExistsError(
                f"Output already exists: {output_path}; use --overwrite to replace it."
            )

    with (
        rasterio.open(FEATURE_RASTER) as feature_dataset,
        rasterio.open(REFERENCE_RASTER) as label_dataset,
    ):
        if (
            feature_dataset.crs is None
            or feature_dataset.crs.to_epsg() != 32644
            or label_dataset.crs != feature_dataset.crs
            or label_dataset.transform != feature_dataset.transform
            or label_dataset.shape != feature_dataset.shape
        ):
            raise ValueError("Feature and WorldCover rasters must share EPSG:32644 grid.")
        feature_stack = feature_dataset.read().astype(np.float32, copy=False)
        labels = label_dataset.read(1)
        split, train_positions, validation_positions, selected_seed, validation_groups = (
            create_spatial_split(
                feature_dataset,
                feature_stack,
                labels,
                block_size_m=block_size_m,
                validation_fraction=validation_fraction,
                random_state=random_state,
            )
        )
        flat_features = feature_stack.reshape(feature_stack.shape[0], -1)
        flat_labels = labels.ravel()
        rng = np.random.default_rng(selected_seed)
        sampled_positions: list[np.ndarray] = []
        sampled_labels: list[np.ndarray] = []
        training_counts: dict[str, int] = {}
        validation_counts: dict[str, int] = {}

        for class_id in CLASS_IDS:
            candidates = train_positions[flat_labels[train_positions] == class_id]
            if candidates.size < 50:
                raise ValueError(
                    f"{CLASS_NAMES[class_id]} has only {candidates.size} "
                    "spatially separated training pixels; at least 50 are required."
                )
            sample_count = min(samples_per_class, int(candidates.size))
            chosen = rng.choice(candidates, size=sample_count, replace=False)
            sampled_positions.append(chosen)
            sampled_labels.append(np.full(sample_count, class_id, dtype=np.uint8))
            training_counts[CLASS_NAMES[class_id]] = sample_count
            validation_counts[CLASS_NAMES[class_id]] = int(
                np.count_nonzero(flat_labels[validation_positions] == class_id)
            )

        sample_positions = np.concatenate(sampled_positions)
        x_train = flat_features[:, sample_positions].T
        y_train = np.concatenate(sampled_labels)
        if x_train.shape[1] != len(FEATURE_NAMES) or not np.isfinite(x_train).all():
            raise ValueError("Training feature matrix contains invalid values or shape.")

        model = RandomForestClassifier(
            n_estimators=300,
            max_features="sqrt",
            min_samples_leaf=2,
            class_weight="balanced_subsample",
            n_jobs=-1,
            random_state=selected_seed,
        )
        model.fit(x_train, y_train)

        write_raster_atomic(
            SPLIT_RASTER,
            split,
            crs=feature_dataset.crs,
            transform=feature_dataset.transform,
            nodata=0,
            descriptions=("spatial_split",),
            tags={
                "values": "0 excluded/unlabelled; 1 training region; 2 validation region",
                "block_size_m": str(block_size_m),
                "validation_fraction": str(validation_fraction),
                "random_state": str(selected_seed),
                "split_unit": "projected spatial blocks",
            },
            overwrite=overwrite,
        )

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        prefix=f".{MODEL_PATH.name}.",
        suffix=".tmp",
        dir=MODEL_PATH.parent,
        delete=False,
    ) as temporary:
        temporary_path = Path(temporary.name)
    try:
        joblib.dump(model, temporary_path)
        temporary_path.replace(MODEL_PATH)
    finally:
        temporary_path.unlink(missing_ok=True)

    metadata = {
        "model": MODEL_PATH.name,
        "estimator": "sklearn.ensemble.RandomForestClassifier",
        "feature_names": list(FEATURE_NAMES),
        "classes": {str(key): value for key, value in CLASS_NAMES.items()},
        "parameters": {
            "n_estimators": 300,
            "max_features": "sqrt",
            "min_samples_leaf": 2,
            "class_weight": "balanced_subsample",
            "n_jobs": -1,
            "random_state": selected_seed,
        },
        "training": {
            "reference": "ESA WorldCover 10 m 2021 v200",
            "reference_year": 2021,
            "feature_acquisition": "Sentinel-2B L2A 2025-05-07",
            "spatial_block_size_m": block_size_m,
            "validation_fraction": validation_fraction,
            "validation_block_count": len(validation_groups),
            "validation_block_ids": validation_groups,
            "training_pixels_by_class": training_counts,
            "validation_reference_pixels_by_class": validation_counts,
            "maximum_training_samples_per_class": samples_per_class,
        },
        "validation_interpretation": (
            "Spatially held-out agreement with ESA WorldCover reference labels; "
            "not independently surveyed ground-truth accuracy."
        ),
    }
    write_text_atomic(
        MODEL_METADATA_PATH,
        json.dumps(metadata, indent=2) + "\n",
        overwrite=overwrite,
    )
    print(
        f"Trained Random Forest with {len(sample_positions):,} samples; "
        f"spatial holdout has {len(validation_positions):,} reference pixels."
    )
    return MODEL_PATH


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--block-size-m", type=int, default=1000)
    parser.add_argument("--validation-fraction", type=float, default=0.25)
    parser.add_argument("--random-state", type=int, default=42)
    parser.add_argument("--samples-per-class", type=int, default=5000)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    train(
        block_size_m=args.block_size_m,
        validation_fraction=args.validation_fraction,
        random_state=args.random_state,
        samples_per_class=args.samples_per_class,
        overwrite=args.overwrite,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
