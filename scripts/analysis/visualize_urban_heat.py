"""Render GHMC heat-intensity, persistence, correlation, and land-cover maps."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.image import AxesImage
from mpl_toolkits.axes_grid1.anchored_artists import AnchoredSizeBar

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.analysis.urban_heat_common import (  # noqa: E402
    BOUNDARY_PATH,
    CLASS_NODATA,
    INTENSITY_COLORS,
    INTENSITY_LABELS,
    OUTPUT_DIR,
    VISUALIZATION_DIR,
)


def _save_figure(figure: plt.Figure, path: Path, *, overwrite: bool) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing to write through symlink: {path}")
    if path.exists() and not overwrite:
        raise FileExistsError(
            f"Output already exists: {path}; use --overwrite to replace it."
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.stem}.", suffix=".png", dir=path.parent
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        figure.savefig(
            temporary_path,
            format="png",
            dpi=180,
            bbox_inches="tight",
            facecolor=figure.get_facecolor(),
        )
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
        plt.close(figure)


def _add_boundary_and_scalebar(
    axis: plt.Axes, boundary: gpd.GeoDataFrame, *, show_scalebar: bool = True
) -> None:
    boundary.boundary.plot(ax=axis, color="#183c3a", linewidth=1.05, zorder=5)
    if show_scalebar:
        axis.add_artist(
            AnchoredSizeBar(
                axis.transData,
                5000,
                "5 km",
                "lower right",
                pad=0.35,
                color="#233a3b",
                frameon=True,
                size_vertical=90,
                fontproperties={"size": 8},
            )
        )
    axis.set_axis_off()


def _intensity_map(
    axis: plt.Axes,
    raster_path: Path,
    date: str,
    boundary: gpd.GeoDataFrame,
    *,
    compact: bool = False,
) -> AxesImage:
    with rasterio.open(raster_path) as dataset:
        values = dataset.read(1)
        extent = (dataset.bounds.left, dataset.bounds.right, dataset.bounds.bottom, dataset.bounds.top)
        masked = np.ma.masked_equal(values, CLASS_NODATA)
    color_map = ListedColormap([INTENSITY_COLORS[index] for index in INTENSITY_LABELS])
    color_map.set_bad((1.0, 1.0, 1.0, 0.0))
    norm = BoundaryNorm(np.arange(0.5, 6.0, 1.0), color_map.N)
    image = axis.imshow(
        masked,
        extent=extent,
        origin="upper",
        cmap=color_map,
        norm=norm,
        interpolation="nearest",
        zorder=1,
    )
    _add_boundary_and_scalebar(axis, boundary, show_scalebar=not compact)
    axis.set_title(date, fontsize=11 if compact else 15, weight="semibold", pad=10)
    return image


def visualize(
    metrics: dict[str, Any],
    *,
    overwrite: bool = False,
) -> list[Path]:
    dates = metrics["observation_dates"]
    individual_paths = [
        VISUALIZATION_DIR / f"heat_intensity_{date}.png" for date in dates
    ]
    output_paths = [
        *individual_paths,
        VISUALIZATION_DIR / "urban_heat_overview.png",
        VISUALIZATION_DIR / "persistent_hotspots.png",
        VISUALIZATION_DIR / "lst_index_correlations.png",
        VISUALIZATION_DIR / "lst_landcover_distributions.png",
    ]
    if not overwrite:
        existing = [path for path in output_paths if path.exists()]
        if existing:
            raise FileExistsError(
                "Urban heat maps already exist: "
                + ", ".join(str(path) for path in existing)
                + "; rerun with --overwrite to replace Phase 6 maps."
            )
    boundary = gpd.read_file(BOUNDARY_PATH).to_crs(metrics["grid"]["crs"])
    if boundary.empty:
        raise ValueError(f"GHMC boundary is empty: {BOUNDARY_PATH}")
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "axes.titlecolor": "#193c3b",
            "figure.facecolor": "#ffffff",
            "axes.facecolor": "#f4f7f8",
        }
    )

    for date, path in zip(dates, individual_paths, strict=True):
        figure, axis = plt.subplots(figsize=(9.0, 7.0), constrained_layout=True)
        image = _intensity_map(
            axis,
            OUTPUT_DIR / f"heat_intensity_{date}.tif",
            date,
            boundary,
        )
        colorbar = figure.colorbar(
            image,
            ax=axis,
            ticks=list(INTENSITY_LABELS),
            fraction=0.035,
            pad=0.025,
        )
        colorbar.ax.set_yticklabels(
            [INTENSITY_LABELS[index] for index in INTENSITY_LABELS]
        )
        colorbar.set_label("Scene-relative category (z-score)", labelpad=12)
        figure.suptitle(
            "GHMC land-surface heat intensity",
            x=0.50,
            y=0.99,
            fontsize=17,
            weight="bold",
            color="#193c3b",
        )
        _save_figure(figure, path, overwrite=overwrite)

    figure, axes = plt.subplots(2, 2, figsize=(13.5, 10.5), constrained_layout=True)
    image = None
    for axis, date in zip(axes.flat, dates, strict=True):
        image = _intensity_map(
            axis,
            OUTPUT_DIR / f"heat_intensity_{date}.tif",
            date,
            boundary,
            compact=True,
        )
    if image is None:
        raise ValueError("No intensity maps were available for the overview.")
    colorbar = figure.colorbar(
        image,
        ax=list(axes.flat),
        ticks=list(INTENSITY_LABELS),
        fraction=0.026,
        pad=0.025,
    )
    colorbar.ax.set_yticklabels(
        [INTENSITY_LABELS[index] for index in INTENSITY_LABELS]
    )
    colorbar.set_label("Scene-relative category (z-score)")
    figure.suptitle(
        "Hyderabad urban heat snapshots | Landsat 8/9 LST",
        fontsize=18,
        weight="bold",
        color="#193c3b",
    )
    _save_figure(
        figure,
        VISUALIZATION_DIR / "urban_heat_overview.png",
        overwrite=overwrite,
    )

    with rasterio.open(OUTPUT_DIR / "persistent_hotspots_3_of_4.tif") as dataset:
        persistence = dataset.read(1)
        extent = (
            dataset.bounds.left,
            dataset.bounds.right,
            dataset.bounds.bottom,
            dataset.bounds.top,
        )
    persistence_masked = np.ma.masked_equal(persistence, CLASS_NODATA)
    figure, axis = plt.subplots(figsize=(9.0, 7.0), constrained_layout=True)
    binary_cmap = ListedColormap(["#e8f0ed", "#c64d43"])
    binary_cmap.set_bad((1.0, 1.0, 1.0, 0.0))
    image = axis.imshow(
        persistence_masked,
        extent=extent,
        origin="upper",
        cmap=binary_cmap,
        vmin=0,
        vmax=1,
        interpolation="nearest",
    )
    _add_boundary_and_scalebar(axis, boundary)
    colorbar = figure.colorbar(image, ax=axis, ticks=[0, 1], fraction=0.035, pad=0.025)
    colorbar.ax.set_yticklabels(["Below persistence threshold", "Hot on ≥3 of 4 dates"])
    colorbar.set_label("Common-valid pixels only")
    figure.suptitle(
        "Persistent scene-relative hotspots | 14 Apr–08 May 2025",
        fontsize=16,
        weight="bold",
        color="#193c3b",
    )
    _save_figure(
        figure,
        VISUALIZATION_DIR / "persistent_hotspots.png",
        overwrite=overwrite,
    )

    correlation_lookup = {
        (item["date"], item["index"]): item["pearson_r"]
        for item in metrics["lst_index_correlations"]
    }
    correlation_indices = ("NDVI", "NDBI", "NDWI")
    correlation_matrix = np.array(
        [
            [correlation_lookup[(date, index)] for index in correlation_indices]
            for date in dates
        ],
        dtype=np.float64,
    )
    figure, axis = plt.subplots(figsize=(7.8, 5.2), constrained_layout=True)
    image = axis.imshow(
        correlation_matrix,
        cmap="RdYlBu_r",
        vmin=-1.0,
        vmax=1.0,
        aspect="auto",
    )
    axis.set_xticks(range(len(correlation_indices)), correlation_indices)
    axis.set_yticks(range(len(dates)), dates)
    axis.set_title("Date-matched LST and Landsat index association", weight="semibold")
    for row in range(len(dates)):
        for column in range(len(correlation_indices)):
            axis.text(
                column,
                row,
                f"{correlation_matrix[row, column]:.2f}",
                ha="center",
                va="center",
                color="#142d2d",
                fontsize=10,
                weight="semibold",
            )
    colorbar = figure.colorbar(image, ax=axis, fraction=0.046, pad=0.04)
    colorbar.set_label("Pearson correlation (r)")
    _save_figure(
        figure,
        VISUALIZATION_DIR / "lst_index_correlations.png",
        overwrite=overwrite,
    )

    class_results = metrics["lst_by_land_cover"]
    figure, axes = plt.subplots(2, 3, figsize=(14.5, 8.0), constrained_layout=False)
    for class_id, class_name in (
        (1, "Built-up"),
        (2, "Vegetation"),
        (3, "Water"),
        (4, "Bare land"),
        (5, "Agricultural land"),
    ):
        axis = axes.flat[class_id - 1]
        class_date_rows = [
            item
            for item in class_results
            if item["class_id"] == class_id and item["pixel_count"] > 0
        ]
        if class_date_rows:
            box_data = [
                {
                    "label": item["date"],
                    "med": item["median_c"],
                    "q1": item["p25_c"],
                    "q3": item["p75_c"],
                    "whislo": item["p10_c"],
                    "whishi": item["p90_c"],
                    "fliers": [],
                }
                for item in class_date_rows
            ]
            artists = axis.bxp(box_data, showfliers=False, patch_artist=True)
            for box in artists["boxes"]:
                box.set_facecolor("#a8d7c2")
                box.set_edgecolor("#387b69")
            for median in artists["medians"]:
                median.set_color("#193c3b")
                median.set_linewidth(1.5)
            axis.tick_params(axis="x", labelrotation=35, labelsize=8)
        else:
            axis.text(0.5, 0.5, "No valid classified pixels", ha="center", va="center")
        axis.set_title(class_name, weight="semibold", fontsize=11)
        axis.set_ylabel("LST (°C)")
        axis.grid(axis="y", alpha=0.22, linewidth=0.7)
    axes.flat[5].set_visible(False)
    figure.tight_layout(rect=(0.0, 0.12, 1.0, 0.93))
    figure.suptitle(
        "LST distributions by predicted Phase 5 land-cover class",
        fontsize=16,
        weight="bold",
        color="#193c3b",
        y=0.98,
    )
    figure.text(
        0.5,
        0.025,
        "Boxes show P25–P75; whiskers show P10–P90. Class map aligned from 20 m to 30 m by nearest neighbour.",
        ha="center",
        fontsize=8.5,
        color="#415858",
    )
    _save_figure(
        figure,
        VISUALIZATION_DIR / "lst_landcover_distributions.png",
        overwrite=overwrite,
    )
    return output_paths


def main() -> int:
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()
    metrics = json.loads((OUTPUT_DIR / "analysis_metrics.json").read_text(encoding="utf-8"))
    visualize(metrics, overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
