#!/usr/bin/env python3
"""Inspect extracted raster metadata and verify GHMC footprint overlap."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import rasterio
from rasterio.errors import RasterioError
from shapely.geometry import box


def _format(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _inspect_raster(
    path: Path,
    root: Path,
    boundary: gpd.GeoDataFrame,
    projected_boundaries: dict[str, object],
) -> dict[str, object]:
    record: dict[str, object] = {
        "path": str(path.relative_to(root)),
        "overlaps_ghmc": False,
        "error": None,
    }
    try:
        with rasterio.open(path) as dataset:
            crs = dataset.crs
            record.update(
                {
                    "crs": crs.to_string() if crs else None,
                    "width": dataset.width,
                    "height": dataset.height,
                    "resolution": [float(value) for value in dataset.res],
                    "nodata": list(dataset.nodatavals),
                    "dtypes": list(dataset.dtypes),
                    "bounds": [
                        float(dataset.bounds.left),
                        float(dataset.bounds.bottom),
                        float(dataset.bounds.right),
                        float(dataset.bounds.top),
                    ],
                    "transform": [float(value) for value in dataset.transform[:6]],
                }
            )
            if crs is None:
                record["error"] = "Raster has no CRS; spatial overlap cannot be checked."
                return record

            crs_key = crs.to_string()
            if crs_key not in projected_boundaries:
                projected_boundaries[crs_key] = boundary.to_crs(crs).geometry.union_all()
            footprint = box(*dataset.bounds)
            overlap = projected_boundaries[crs_key].intersects(footprint)
            record["overlaps_ghmc"] = bool(overlap)
            if not overlap:
                record["error"] = "Raster footprint does not overlap the GHMC boundary."
    except (RasterioError, OSError) as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"
    return record


def _write_report(records: list[dict[str, object]], report_path: Path) -> None:
    lines = [
        "# Extracted raster validation",
        "",
        f"**Generated:** {datetime.now(timezone.utc).isoformat()}",
        "",
        "This is a metadata and footprint check only. Raster pixel values and",
        "valid-pixel percentages have not been evaluated.",
        "",
        "| Raster | CRS | Width × height | Resolution | NoData | Data type | Bounds | Transform (a,b,c,d,e,f) | GHMC overlap |",
        "|---|---|---:|---|---|---|---|---|---|",
    ]
    for row in records:
        path = str(row["path"]).replace("|", "\\|")
        values = [
            str(row.get("crs", "—")),
            (
                f'{row["width"]} × {row["height"]}'
                if "width" in row
                else "—"
            ),
            _format(row["resolution"]) if "resolution" in row else "—",
            _format(row["nodata"]) if "nodata" in row else "—",
            _format(row["dtypes"]) if "dtypes" in row else "—",
            _format(row["bounds"]) if "bounds" in row else "—",
            _format(row["transform"]) if "transform" in row else "—",
            "yes" if row["overlaps_ghmc"] else "no",
        ]
        lines.append("| `" + path + "` | " + " | ".join(values) + " |")
    errors = [row for row in records if row["error"]]
    lines.extend(["", "## Errors", ""])
    if errors:
        lines.extend(f'- `{row["path"]}`: {row["error"]}' for row in errors)
    else:
        lines.append("None.")
    lines.extend(
        [
            "",
            "NoData is the value advertised by each source raster; the percentage",
            "of NoData and the cloud-masked/valid pixel percentages are reserved",
            "for the processing quality-control report.",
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
        help="Project root (defaults to the repository containing this script).",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="Output Markdown report (default: docs/RASTER_VALIDATION.md).",
    )
    args = parser.parse_args()
    root = args.project_root.resolve()
    boundary_path = root / "data/raw/boundaries/ghmc-area.geojson"
    if not boundary_path.is_file():
        parser.error(f"GHMC boundary not found: {boundary_path}")

    raster_paths = sorted(
        list((root / "data/processed/landsat/source_bands").rglob("*.TIF"))
        + list((root / "data/processed/sentinel/source_bands").rglob("*.jp2"))
    )
    if not raster_paths:
        parser.error("No extracted rasters found; run extract_satellite_bands.py first.")

    boundary = gpd.read_file(boundary_path)
    if boundary.empty or boundary.geometry.isna().all():
        parser.error(f"GHMC boundary contains no geometries: {boundary_path}")
    if boundary.crs is None:
        # RFC 7946 GeoJSON without a CRS member uses WGS 84 longitude/latitude.
        boundary = boundary.set_crs("EPSG:4326")
    projected_boundaries: dict[str, object] = {}
    records = [
        _inspect_raster(path, root, boundary, projected_boundaries)
        for path in raster_paths
    ]
    report_path = (
        args.report.resolve()
        if args.report and args.report.is_absolute()
        else (root / args.report).resolve()
        if args.report
        else root / "docs/RASTER_VALIDATION.md"
    )
    _write_report(records, report_path)

    failed = [row for row in records if row["error"]]
    print(
        f"Validated {len(records)} raster(s): "
        f"{len(records) - len(failed)} passed, {len(failed)} error(s)."
    )
    print(f"Report: {report_path}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
