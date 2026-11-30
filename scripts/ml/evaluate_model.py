"""Evaluate spatially held-out WorldCover pixels and report mapped class areas."""

from __future__ import annotations

import argparse
import csv
import json
import os
import tempfile
from pathlib import Path

import geopandas as gpd
import joblib
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.patches import Patch
from rasterio.features import geometry_mask
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    classification_report,
    cohen_kappa_score,
    confusion_matrix,
    f1_score,
)

from landcover_common import (
    CLASS_COLORS,
    CLASS_IDS,
    CLASS_NAMES,
    FEATURE_NAMES,
    FEATURE_RASTER,
    MODEL_METADATA_PATH,
    MODEL_PATH,
    NODATA_FLOAT,
    OUTPUT_DIR,
    PREDICTION_RASTER,
    REFERENCE_RASTER,
    ROOT,
    SPLIT_RASTER,
    assert_same_grid,
    write_text_atomic,
)


METRICS_PATH = OUTPUT_DIR / "evaluation_metrics.json"
CONFUSION_MATRIX_PATH = OUTPUT_DIR / "confusion_matrix.csv"
CLASS_METRICS_PATH = OUTPUT_DIR / "class_metrics.csv"
AREA_SUMMARY_PATH = OUTPUT_DIR / "class_area_summary.csv"
MAP_PATH = ROOT / "data/processed/visualizations/land_cover_2025-05-07.png"
REPORT_PATH = ROOT / "docs/LAND_COVER_CLASSIFICATION.md"


def _write_csv(
    path: Path, header: list[str], rows: list[list[object]], *, overwrite: bool
) -> None:
    if path.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {path}")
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


def _render_map(
    values: np.ndarray,
    dataset: rasterio.io.DatasetReader,
    *,
    overwrite: bool,
) -> None:
    if MAP_PATH.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {MAP_PATH}")
    MAP_PATH.parent.mkdir(parents=True, exist_ok=True)
    colors = [CLASS_COLORS[class_id] for class_id in CLASS_IDS]
    color_map = ListedColormap(colors)
    color_map.set_bad("#f2f5f4")
    norm = BoundaryNorm(
        np.arange(min(CLASS_IDS) - 0.5, max(CLASS_IDS) + 1.5, 1),
        color_map.N,
    )
    masked = np.ma.masked_equal(values, 0)
    figure, axis = plt.subplots(figsize=(11, 8), constrained_layout=True)
    axis.imshow(
        masked,
        cmap=color_map,
        norm=norm,
        extent=(
            dataset.bounds.left,
            dataset.bounds.right,
            dataset.bounds.bottom,
            dataset.bounds.top,
        ),
        origin="upper",
        interpolation="nearest",
    )
    boundary = gpd.read_file(ROOT / "data/raw/boundaries/ghmc-area.geojson")
    if boundary.crs is None:
        boundary = boundary.set_crs("EPSG:4326")
    boundary.to_crs(dataset.crs).boundary.plot(
        ax=axis, color="#263238", linewidth=1.0, zorder=3
    )
    axis.set_title(
        "GREEN SHIELD | Hyderabad Land Cover",
        loc="left",
        fontsize=17,
        fontweight="bold",
        color="#173b32",
        pad=16,
    )
    axis.text(
        0.0,
        1.01,
        "Sentinel-2B L2A · 7 May 2025 · 20 m · Random Forest",
        transform=axis.transAxes,
        fontsize=10,
        color="#53645d",
    )
    axis.set_xlabel("Easting (km)")
    axis.set_ylabel("Northing (km)")
    axis.xaxis.set_major_formatter(lambda value, _: f"{value / 1000:.0f}")
    axis.yaxis.set_major_formatter(lambda value, _: f"{value / 1000:.0f}")
    legend = [
        Patch(facecolor=CLASS_COLORS[class_id], label=CLASS_NAMES[class_id])
        for class_id in CLASS_IDS
    ]
    axis.legend(
        handles=legend,
        title="Predicted class",
        loc="lower left",
        frameon=True,
        framealpha=0.95,
    )
    axis.set_aspect("equal")
    figure.text(
        0.99,
        0.005,
        "Reference labels: ESA WorldCover 2021 v200; 4-year temporal offset.",
        ha="right",
        fontsize=8,
        color="#53645d",
    )

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{MAP_PATH.stem}.", suffix=".png", dir=MAP_PATH.parent
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        figure.savefig(temporary_path, dpi=180, facecolor="white")
        os.replace(temporary_path, MAP_PATH)
    finally:
        plt.close(figure)
        temporary_path.unlink(missing_ok=True)


def evaluate(*, chunk_size: int = 150_000, overwrite: bool = False) -> dict[str, object]:
    if chunk_size < 1:
        raise ValueError("Evaluation chunk size must be positive.")
    outputs = (
        METRICS_PATH,
        CONFUSION_MATRIX_PATH,
        CLASS_METRICS_PATH,
        AREA_SUMMARY_PATH,
        MAP_PATH,
        REPORT_PATH,
    )
    existing = [path for path in outputs if path.exists()]
    if existing and not overwrite:
        raise FileExistsError(
            "Evaluation output already exists: "
            + ", ".join(str(path) for path in existing)
            + "; use --overwrite to replace them."
        )

    model_metadata = json.loads(MODEL_METADATA_PATH.read_text(encoding="utf-8"))
    if tuple(model_metadata.get("feature_names", ())) != FEATURE_NAMES:
        raise ValueError("Model metadata does not match the prepared feature order.")
    model = joblib.load(MODEL_PATH)

    with (
        rasterio.open(FEATURE_RASTER) as feature_dataset,
        rasterio.open(REFERENCE_RASTER) as reference_dataset,
        rasterio.open(SPLIT_RASTER) as split_dataset,
        rasterio.open(PREDICTION_RASTER) as prediction_dataset,
    ):
        for candidate in (
            reference_dataset,
            split_dataset,
            prediction_dataset,
        ):
            assert_same_grid(feature_dataset, candidate)
        if (
            feature_dataset.crs is None
            or feature_dataset.crs.to_epsg() != 32644
            or feature_dataset.res != (20.0, 20.0)
        ):
            raise ValueError("Phase 5 rasters must preserve the EPSG:32644 20 m grid.")

        features = feature_dataset.read().astype(np.float32, copy=False)
        labels = reference_dataset.read(1)
        split = split_dataset.read(1)
        prediction = prediction_dataset.read(1)
        feature_valid = np.all(
            np.isfinite(features) & (features != NODATA_FLOAT), axis=0
        )
        validation = (
            (split == 2)
            & feature_valid
            & np.isin(labels, CLASS_IDS)
        )
        validation_positions = np.flatnonzero(validation)
        if validation_positions.size == 0:
            raise ValueError("No reference-labelled pixels in spatial validation blocks.")

        flat_features = features.reshape(features.shape[0], -1)
        predicted_validation = np.empty(validation_positions.size, dtype=np.uint8)
        for start in range(0, validation_positions.size, chunk_size):
            batch_positions = validation_positions[start : start + chunk_size]
            predicted_validation[start : start + chunk_size] = model.predict(
                flat_features[:, batch_positions].T
            ).astype(np.uint8)
        reference_validation = labels.ravel()[validation_positions].astype(np.uint8)
        matrix = confusion_matrix(
            reference_validation,
            predicted_validation,
            labels=CLASS_IDS,
        )
        class_report = classification_report(
            reference_validation,
            predicted_validation,
            labels=CLASS_IDS,
            target_names=[CLASS_NAMES[class_id] for class_id in CLASS_IDS],
            output_dict=True,
            zero_division=0,
        )
        metrics: dict[str, object] = {
            "validation_type": "spatially held-out reference-label agreement",
            "reference_dataset": "ESA WorldCover 10 m 2021 v200",
            "reference_year": 2021,
            "feature_acquisition": "Sentinel-2B L2A 2025-05-07",
            "temporal_offset_years": 4,
            "validation_pixels": int(validation_positions.size),
            "validation_blocks": int(
                model_metadata["training"]["validation_block_count"]
            ),
            "overall_accuracy_against_reference": float(
                accuracy_score(reference_validation, predicted_validation)
            ),
            "balanced_accuracy_against_reference": float(
                balanced_accuracy_score(reference_validation, predicted_validation)
            ),
            "macro_f1_against_reference": float(
                f1_score(
                    reference_validation,
                    predicted_validation,
                    labels=CLASS_IDS,
                    average="macro",
                    zero_division=0,
                )
            ),
            "weighted_f1_against_reference": float(
                f1_score(
                    reference_validation,
                    predicted_validation,
                    labels=CLASS_IDS,
                    average="weighted",
                    zero_division=0,
                )
            ),
            "cohen_kappa_against_reference": float(
                cohen_kappa_score(reference_validation, predicted_validation, labels=CLASS_IDS)
            ),
            "class_metrics": class_report,
            "confusion_matrix_reference_rows_prediction_columns": matrix.tolist(),
            "class_order": {
                str(class_id): CLASS_NAMES[class_id] for class_id in CLASS_IDS
            },
            "interpretation": (
                "Metrics use spatially disjoint holdout blocks, but the holdout "
                "labels come from the same 2021 ESA WorldCover map as training. "
                "They measure agreement with that reference, not independently "
                "surveyed ground-truth accuracy."
            ),
        }

        if prediction_dataset.nodata != 0:
            raise ValueError("Predicted class raster must declare 0 as NoData.")
        if not set(np.unique(prediction)).issubset({0, *CLASS_IDS}):
            raise ValueError("Prediction raster contains class codes outside the five classes.")
        if np.any((prediction > 0) & ~feature_valid):
            raise ValueError("Predictions exist where the Sentinel feature stack is invalid.")

        boundary = gpd.read_file(ROOT / "data/raw/boundaries/ghmc-area.geojson")
        if boundary.crs is None:
            boundary = boundary.set_crs("EPSG:4326")
        projected_geometry = boundary.to_crs(feature_dataset.crs).geometry.union_all()
        inside = geometry_mask(
            [projected_geometry],
            out_shape=(feature_dataset.height, feature_dataset.width),
            transform=feature_dataset.transform,
            invert=True,
            all_touched=False,
        )
        if np.any((prediction > 0) & ~inside):
            raise ValueError("Land-cover predictions extend outside the GHMC boundary.")

        valid_predictions = prediction[prediction > 0]
        if valid_predictions.size == 0:
            raise ValueError("Prediction raster has no classified pixels.")
        pixel_area_km2 = abs(
            feature_dataset.transform.a * feature_dataset.transform.e
            - feature_dataset.transform.b * feature_dataset.transform.d
        ) / 1_000_000.0
        ghmc_area_km2 = float(projected_geometry.area / 1_000_000.0)
        classified_area_km2 = float(valid_predictions.size * pixel_area_km2)
        area_rows: list[list[object]] = []
        area_summary: dict[str, dict[str, float | int]] = {}
        for class_id in CLASS_IDS:
            pixel_count = int(np.count_nonzero(valid_predictions == class_id))
            area_km2 = pixel_count * pixel_area_km2
            percent_classified = 100.0 * pixel_count / valid_predictions.size
            percent_ghmc = 100.0 * area_km2 / ghmc_area_km2
            area_summary[CLASS_NAMES[class_id]] = {
                "pixels": pixel_count,
                "area_km2": area_km2,
                "percent_of_classified_area": percent_classified,
                "percent_of_ghmc_polygon_area": percent_ghmc,
            }
            area_rows.append(
                [
                    class_id,
                    CLASS_NAMES[class_id],
                    pixel_count,
                    f"{area_km2:.6f}",
                    f"{percent_classified:.4f}",
                    f"{percent_ghmc:.4f}",
                ]
            )
        if not np.isclose(
            sum(float(item["percent_of_classified_area"]) for item in area_summary.values()),
            100.0,
            atol=0.01,
        ):
            raise AssertionError("Class percentages do not sum to 100 percent.")

        _render_map(prediction, prediction_dataset, overwrite=overwrite)

    metrics["class_area_km2_and_percentages"] = area_summary
    metrics["classified_pixels"] = int(valid_predictions.size)
    metrics["classified_area_km2"] = classified_area_km2
    metrics["ghmc_polygon_area_km2_projected"] = ghmc_area_km2
    metrics["mapped_coverage_percent_of_ghmc_polygon"] = (
        100.0 * classified_area_km2 / ghmc_area_km2
    )
    metrics["raster"] = {
        "path": str(PREDICTION_RASTER.relative_to(ROOT)),
        "crs": "EPSG:32644",
        "resolution_m": 20,
        "nodata": 0,
    }

    _write_csv(
        CONFUSION_MATRIX_PATH,
        ["Reference / predicted"]
        + [CLASS_NAMES[class_id] for class_id in CLASS_IDS],
        [
            [CLASS_NAMES[class_id], *matrix[row_index].tolist()]
            for row_index, class_id in enumerate(CLASS_IDS)
        ],
        overwrite=overwrite,
    )
    class_metric_rows = [
        [
            CLASS_NAMES[class_id],
            int(class_report[CLASS_NAMES[class_id]]["support"]),
            f"{float(class_report[CLASS_NAMES[class_id]]['precision']):.6f}",
            f"{float(class_report[CLASS_NAMES[class_id]]['recall']):.6f}",
            f"{float(class_report[CLASS_NAMES[class_id]]['f1-score']):.6f}",
        ]
        for class_id in CLASS_IDS
    ]
    _write_csv(
        CLASS_METRICS_PATH,
        ["Class", "Spatial holdout support", "Precision", "Recall", "F1"],
        class_metric_rows,
        overwrite=overwrite,
    )
    _write_csv(
        AREA_SUMMARY_PATH,
        [
            "Class ID",
            "Class",
            "Pixels",
            "Area km2",
            "Percent of classified area",
            "Percent of GHMC polygon area",
        ],
        area_rows,
        overwrite=overwrite,
    )
    write_text_atomic(
        METRICS_PATH,
        json.dumps(metrics, indent=2) + "\n",
        overwrite=overwrite,
    )

    report_lines = [
        "# Phase 5 — Land-cover classification",
        "",
        "## Data and method",
        "",
        "- **Study area:** GHMC, Hyderabad, Telangana.",
        "- **Predictor image:** Sentinel-2B Level-2A acquired 2025-05-07.",
        "- **Reference labels:** ESA WorldCover 10 m 2021 v200, tile N15E078; "
        "CC BY 4.0.",
        "- **Temporal limitation:** the reference map predates the Sentinel image "
        "by four years. Land-cover changes can create label disagreement; the "
        "2021 labels are not contemporaneous field observations.",
        "- **Grid:** 20 m, EPSG:32644; source 10 m bands are averaged to the "
        "validated native 20 m Sentinel index grid.",
        "- **Features:** " + ", ".join(FEATURE_NAMES) + ".",
        "- **Model:** Random Forest with 300 trees, square-root feature sampling, "
        "minimum leaf size 2, balanced subsampling and fixed seed.",
        "- **Spatial split:** disjoint 1 km projected blocks; "
        f"{metrics['validation_pixels']:,} reference-labelled validation pixels "
        f"across {metrics['validation_blocks']} holdout blocks.",
        "- **Training sample:** 5,000 reference-labelled pixels per class, "
        "sampled only from training blocks (25,000 total); validation uses all "
        "eligible reference-labelled pixels in its spatial blocks.",
        "- **Masking:** Sentinel SCL clear land/water classes 4, 5 and 6; clouds, "
        "shadows, snow/ice, defective/unclassified classes, invalid feature pixels "
        "and pixels outside GHMC are NoData.",
        "",
        "### ESA WorldCover class mapping",
        "",
        "| Project class | ESA WorldCover 2021 codes |",
        "|---|---|",
        "| Built-up | 50 |",
        "| Vegetation | 10, 20, 30, 90, 95, 100 |",
        "| Water | 80 |",
        "| Bare land | 60 (bare/sparse vegetation) |",
        "| Agricultural land | 40 (cropland) |",
        "",
        "The map's 10 m categorical labels are transferred to the 20 m projected "
        "grid with nearest-neighbour sampling. This retains a real reference "
        "class at each target pixel centre; it does not invent labels.",
        "",
        "## Spatial holdout comparison",
        "",
        f"- Overall accuracy against spatially held-out ESA reference labels: "
        f"**{metrics['overall_accuracy_against_reference']:.4f}**.",
        f"- Balanced accuracy against reference: "
        f"**{metrics['balanced_accuracy_against_reference']:.4f}**.",
        f"- Macro F1: **{metrics['macro_f1_against_reference']:.4f}**.",
        f"- Weighted F1: **{metrics['weighted_f1_against_reference']:.4f}**.",
        f"- Cohen's kappa: **{metrics['cohen_kappa_against_reference']:.4f}**.",
        "",
        "These figures quantify agreement with a held-out spatial portion of the "
        "same ESA WorldCover 2021 product used for training. They are **not "
        "independent ground-truth accuracy estimates**. No contemporaneous field "
        "survey or separately sourced validation labels were available.",
        "",
        "### Confusion matrix",
        "",
        "Rows are ESA reference classes; columns are predicted classes.",
        "",
        "| Reference / predicted | "
        + " | ".join(CLASS_NAMES[class_id] for class_id in CLASS_IDS)
        + " |",
        "|---|" + "---:|" * len(CLASS_IDS),
    ]
    for row_index, class_id in enumerate(CLASS_IDS):
        report_lines.append(
            f"| {CLASS_NAMES[class_id]} | "
            + " | ".join(str(value) for value in matrix[row_index])
            + " |"
        )
    report_lines.extend(
        [
            "",
            "### Per-class metrics",
            "",
            "| Class | Holdout support | Precision | Recall | F1 |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for class_id in CLASS_IDS:
        class_name = CLASS_NAMES[class_id]
        class_values = class_report[class_name]
        report_lines.append(
            f"| {class_name} | {int(class_values['support']):,} | "
            f"{float(class_values['precision']):.4f} | "
            f"{float(class_values['recall']):.4f} | "
            f"{float(class_values['f1-score']):.4f} |"
        )
    report_lines.extend(
        [
            "",
            "Bare-land precision is low, and agricultural-land precision is "
            "limited; both classes are substantially overpredicted relative to "
            "their WorldCover holdout frequency. These class-level results "
            "restrict the map to exploratory use until the model is improved and "
            "validated against contemporary independent reference data.",
            "",
            "Machine-readable metrics are in "
            "[evaluation_metrics.json](../data/processed/land_cover/"
            "evaluation_metrics.json) and "
            "[class_metrics.csv](../data/processed/land_cover/class_metrics.csv).",
            "",
            "## Predicted area",
            "",
            f"Classified area: **{classified_area_km2:.2f} km²** "
            f"({metrics['mapped_coverage_percent_of_ghmc_polygon']:.2f}% of the "
            f"{ghmc_area_km2:.2f} km² projected GHMC polygon area). Percentages "
            "below use only classified pixels as their denominator.",
            "",
            "| Class | Area (km²) | Percent of classified area |",
            "|---|---:|---:|",
        ]
    )
    for class_id in CLASS_IDS:
        values = area_summary[CLASS_NAMES[class_id]]
        report_lines.append(
            f"| {CLASS_NAMES[class_id]} | {values['area_km2']:.2f} | "
            f"{values['percent_of_classified_area']:.2f}% |"
        )
    report_lines.extend(
        [
            "",
            f"![GHMC land-cover classification](../data/processed/visualizations/"
            f"{MAP_PATH.name})",
            "",
            "## Outputs and limitations",
            "",
            "- Classified raster: "
            "[land_cover_2025-05-07.tif](../data/processed/land_cover/"
            "land_cover_2025-05-07.tif), EPSG:32644, 20 m, class-code NoData 0.",
            "- Visualization: "
            f"[{MAP_PATH.name}](../data/processed/visualizations/{MAP_PATH.name}).",
            "- Confusion matrix, class metrics and area totals are saved beside the "
            "raster in `data/processed/land_cover/`.",
            "- WorldCover class 60 combines bare ground and sparse vegetation; "
            "class 40 is broad cropland. The five project classes inherit those "
            "source definitions and are not finer distinctions.",
            "- The reported area is planar pixel area in the EPSG:32644 grid. "
            "Cloud/shadow/invalid feature pixels and unmapped ESA classes remain "
            "NoData and are not counted as a class.",
            "- Area shares are model estimates, not measured land-cover totals. "
            "Given the weak bare-land and agricultural precision, they should not "
            "be used as authoritative statistics.",
            "- Results are a preliminary model/reference agreement assessment, "
            "not a substitute for contemporary field validation.",
            "",
            "## Source and attribution",
            "",
            "Zanaga et al. (2022), *ESA WorldCover 10 m 2021 v200*, "
            "[doi:10.5281/zenodo.7254221](https://doi.org/10.5281/zenodo.7254221). "
            "Licensed CC BY 4.0. Map attribution: © ESA WorldCover project 2021 / "
            "Contains modified Copernicus Sentinel data (2021) processed by ESA "
            "WorldCover consortium.",
            "",
        ]
    )
    write_text_atomic(
        REPORT_PATH,
        "\n".join(report_lines),
        overwrite=overwrite,
    )
    print(
        f"Evaluation complete: {validation_positions.size:,} spatially held-out "
        f"reference pixels; overall agreement "
        f"{metrics['overall_accuracy_against_reference']:.4f}; "
        f"{classified_area_km2:.2f} km2 mapped."
    )
    return metrics


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chunk-size", type=int, default=150_000)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    evaluate(chunk_size=args.chunk_size, overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
