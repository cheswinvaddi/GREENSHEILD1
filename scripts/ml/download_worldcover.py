"""Download the single ESA WorldCover tile covering GHMC."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

import rasterio

from landcover_common import WORLD_COVER_RASTER, WORLD_COVER_URL


def validate_tile(path: Path) -> tuple[str, tuple[float, float, float, float]]:
    with rasterio.open(path) as dataset:
        if dataset.crs is None or dataset.crs.to_epsg() != 4326:
            raise ValueError(f"Expected ESA WorldCover tile in EPSG:4326: {path}")
        if dataset.count != 1 or dataset.dtypes[0] != "uint8":
            raise ValueError(f"Unexpected WorldCover raster bands or type: {path}")
        bounds = tuple(float(value) for value in dataset.bounds)
        if not (
            bounds[0] <= 78.2384
            and bounds[2] >= 78.6230
            and bounds[1] <= 17.2892
            and bounds[3] >= 17.5634
        ):
            raise ValueError(f"WorldCover tile does not cover GHMC: {bounds}")
        return dataset.crs.to_string(), bounds


def download_tile(*, overwrite: bool = False) -> Path:
    output = WORLD_COVER_RASTER
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() and not overwrite:
        validate_tile(output)
        print(f"Using existing validated reference tile: {output}")
        return output

    head_request = Request(WORLD_COVER_URL, method="HEAD")
    with urlopen(head_request, timeout=60) as response:
        expected_size = int(response.headers.get("Content-Length", "0"))
        etag = response.headers.get("ETag")
        last_modified = response.headers.get("Last-Modified")
    if expected_size <= 0:
        raise OSError("WorldCover server did not provide a valid content length.")

    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{output.name}.", suffix=".download", dir=output.parent
    )
    temporary_path = Path(temporary_name)
    try:
        downloaded = 0
        with os.fdopen(descriptor, "wb") as target, urlopen(
            WORLD_COVER_URL, timeout=120
        ) as response:
            while chunk := response.read(1024 * 1024):
                target.write(chunk)
                downloaded += len(chunk)
        if downloaded != expected_size:
            raise OSError(
                f"WorldCover download size mismatch: expected {expected_size}, "
                f"received {downloaded} bytes."
            )
        validate_tile(temporary_path)
        os.replace(temporary_path, output)
    finally:
        temporary_path.unlink(missing_ok=True)

    manifest_path = output.with_suffix(".json")
    manifest = {
        "dataset": "ESA WorldCover 10 m 2021 v200",
        "url": WORLD_COVER_URL,
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        "bytes": expected_size,
        "etag": etag,
        "last_modified": last_modified,
        "license": "Creative Commons Attribution 4.0 International (CC BY 4.0)",
    }
    descriptor, temporary_manifest_name = tempfile.mkstemp(
        prefix=f".{manifest_path.name}.",
        suffix=".tmp",
        dir=manifest_path.parent,
        text=True,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            json.dump(manifest, target, indent=2)
            target.write("\n")
        os.replace(temporary_manifest_name, manifest_path)
    finally:
        Path(temporary_manifest_name).unlink(missing_ok=True)

    print(f"Downloaded {expected_size:,} bytes to {output}")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace the existing reference tile after a successful download.",
    )
    args = parser.parse_args()
    download_tile(overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
