#!/usr/bin/env python3
"""Run per-scene Landsat and Sentinel preprocessing and write a QC report."""

from __future__ import annotations

import argparse
import json
import tarfile
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import rasterio

from process_landsat import discover_landsat_scenes, process_landsat_scene
from process_sentinel import discover_sentinel_products, process_sentinel_product
from processing_common import load_ghmc_boundary


EXPECTED_ERRORS = (
    OSError,
    ValueError,
    RuntimeError,
    KeyError,
    tarfile.TarError,
    zipfile.BadZipFile,
    ET.ParseError,
    rasterio.errors.RasterioError,
)


def _package_versions() -> dict[str, str]:
    packages = ("numpy", "rasterio", "geopandas", "shapely", "pyproj", "matplotlib")
    versions: dict[str, str] = {}
    for package in packages:
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = "not installed"
    return versions


def _write_quality_report(
    records: list[dict[str, Any]],
    errors: list[dict[str, str]],
    report_path: Path,
) -> None:
    lines = [
        "# Satellite preprocessing quality report",
        "",
        f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
        "**Study area:** GHMC, Hyderabad, Telangana",
        "**Output CRS:** EPSG:32644 (WGS 84 / UTM zone 44N)",
        "",
        "Each acquisition is processed independently; dates are not composited.",
        "Percentages use pixels whose centers fall inside GHMC as the denominator.",
        "NoData, cloud, saturation, other-QA, and valid categories are disjoint.",
        "",
        "## Runtime versions",
        "",
    ]
    lines.extend(f"- `{name}`: `{package_version}`" for name, package_version in _package_versions().items())
    lines.extend(
        [
            "",
            "## Output quality",
            "",
            "| Product | Source acquisition | Dimensions | Resolution (m) | Valid % | Cloud/shadow % | NoData % | Saturated % | Other QA % |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in records:
        lines.append(
            "| "
            + " | ".join(
                (
                    str(row["product"]),
                    f"`{row['source']}`",
                    f"{row['width']} × {row['height']}",
                    _format_resolution(row["resolution"]),
                    f"{row['valid_percent']:.4f}",
                    f"{row['cloud_masked_percent']:.4f}",
                    f"{row['nodata_percent']:.4f}",
                    f"{row['saturated_percent']:.4f}",
                    f"{row['other_qa_masked_percent']:.4f}",
                )
            )
            + " |"
        )
    lines.extend(["", "## Processing errors", ""])
    if errors:
        lines.extend(
            f'- `{item["source"]}` ({item["stage"]}): {item["error"]}'
            for item in errors
        )
    else:
        lines.append("None.")
    lines.extend(
        [
            "",
            "All output rasters are cropped to the GHMC bounding window and set to",
            "NoData outside the boundary using pixel-center inclusion. Source",
            "archives remain unchanged. Review source-specific valid percentages",
            "before comparing dates or using a scene for downstream analysis.",
            "",
        ]
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")


def _format_resolution(resolution: list[float]) -> str:
    return " × ".join(f"{value:g}" for value in resolution)


def _write_clip_manifest(
    records: list[dict[str, Any]], manifest_path: Path
) -> None:
    manifest = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "crs": "EPSG:32644",
        "clip_boundary": "data/raw/boundaries/ghmc-area.geojson",
        "pixel_inclusion": "pixel center inside GHMC polygon",
        "date_policy": "each acquisition is a separate output; no temporal compositing",
        "sentinel_resampling": (
            "10 m B02/B03/B04/B08 reflectance averaged to the native 20 m B11/SCL grid"
        ),
        "outputs": [row["output"] for row in records],
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project-root",
        type=Path,
        default=Path(__file__).resolve().parents[2],
        help="Project root (defaults to the repository containing this script).",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace existing derived rasters; source archives and extracted source bands are never changed.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="Quality report path (default: docs/PREPROCESSING_REPORT.md).",
    )
    args = parser.parse_args()
    root = args.project_root.resolve()
    boundary_path = root / "data/raw/boundaries/ghmc-area.geojson"
    boundary = load_ghmc_boundary(boundary_path)
    records: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    landsat_scenes = discover_landsat_scenes(root)
    sentinel_products = discover_sentinel_products(root)
    if not landsat_scenes:
        errors.append(
            {
                "source": "data/processed/landsat/source_bands",
                "stage": "Landsat discovery",
                "error": "No extracted Landsat scene directories found.",
            }
        )
    if not sentinel_products:
        errors.append(
            {
                "source": "data/processed/sentinel/source_bands",
                "stage": "Sentinel discovery",
                "error": "No extracted Sentinel product directories found.",
            }
        )

    for scene in landsat_scenes:
        try:
            records.extend(
                process_landsat_scene(
                    scene,
                    root=root,
                    boundary=boundary,
                    overwrite=args.overwrite,
                )
            )
        except EXPECTED_ERRORS as exc:
            errors.append(
                {
                    "source": scene.name,
                    "stage": "Landsat processing",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    for product in sentinel_products:
        try:
            records.extend(
                process_sentinel_product(
                    product,
                    root=root,
                    boundary=boundary,
                    overwrite=args.overwrite,
                )
            )
        except EXPECTED_ERRORS as exc:
            errors.append(
                {
                    "source": product.name,
                    "stage": "Sentinel processing",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

    report_path = (
        args.report.resolve()
        if args.report and args.report.is_absolute()
        else (root / args.report).resolve()
        if args.report
        else root / "docs/PREPROCESSING_REPORT.md"
    )
    _write_quality_report(records, errors, report_path)
    _write_clip_manifest(
        records, root / "data/processed/ghmc/clipped/manifest.json"
    )
    print(
        f"Preprocessing finished: {len(records)} output(s), "
        f"{len(errors)} error(s)."
    )
    print(f"Quality report: {report_path}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
