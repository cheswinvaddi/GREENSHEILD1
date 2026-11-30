#!/usr/bin/env python3
"""Extract only the required Landsat and Sentinel source bands."""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import sys
import tarfile
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO


LANDSAT_BANDS = (
    "ST_B10",
    "ST_QA",
    "ST_CDIST",
    "SR_B2",
    "SR_B3",
    "SR_B4",
    "SR_B5",
    "SR_B6",
    "QA_PIXEL",
    "QA_RADSAT",
)

# Keep the four 10 m optical bands at native resolution. B11 and SCL are
# available at 20 m; extracting their 60 m duplicates is unnecessary here.
SENTINEL_ASSETS = {
    "B02": "10m",
    "B03": "10m",
    "B04": "10m",
    "B08": "10m",
    "B11": "20m",
    "SCL": "20m",
}


@dataclass(frozen=True)
class Asset:
    archive: Path
    member_name: str
    output_path: Path
    size: int
    container: str


def _project_path(root: Path, value: Path) -> Path:
    return value.resolve() if value.is_absolute() else (root / value).resolve()


def _find_landsat_assets(archive_path: Path, output_root: Path) -> list[Asset]:
    assets: list[Asset] = []
    with tarfile.open(archive_path, mode="r:*") as archive:
        members = archive.getmembers()
        for band in LANDSAT_BANDS:
            expected_name = f"{archive_path.stem}_{band}.TIF"
            matches = [
                member
                for member in members
                if PurePosixPath(member.name).name == expected_name
            ]
            if len(matches) != 1:
                raise ValueError(
                    f"{archive_path}: expected exactly one {expected_name}, "
                    f"found {len(matches)}"
                )
            member = matches[0]
            if not member.isfile() or member.size <= 0:
                raise ValueError(f"{archive_path}: {expected_name} is not a non-empty regular file")
            assets.append(
                Asset(
                    archive=archive_path,
                    member_name=member.name,
                    output_path=(
                        output_root
                        / "landsat"
                        / "source_bands"
                        / archive_path.stem
                        / expected_name
                    ),
                    size=member.size,
                    container="tar",
                )
            )
    return assets


def _find_sentinel_assets(archive_path: Path, output_root: Path) -> list[Asset]:
    assets: list[Asset] = []
    product_name = archive_path.name.removesuffix(".zip")
    with zipfile.ZipFile(archive_path) as archive:
        members = archive.infolist()
        for band, resolution in SENTINEL_ASSETS.items():
            suffix = f"_{band}_{resolution}.jp2"
            matches = [
                member
                for member in members
                if PurePosixPath(member.filename).name.endswith(suffix)
                and "IMG_DATA" in PurePosixPath(member.filename).parts
                and f"R{resolution}" in PurePosixPath(member.filename).parts
            ]
            if len(matches) != 1:
                raise ValueError(
                    f"{archive_path}: expected exactly one {band} at {resolution}, "
                    f"found {len(matches)}"
                )
            member = matches[0]
            member_path = PurePosixPath(member.filename)
            mode = member.external_attr >> 16
            if member_path.is_absolute() or ".." in member_path.parts:
                raise ValueError(f"{archive_path}: unsafe ZIP member path {member.filename!r}")
            if stat.S_ISLNK(mode) or member.file_size <= 0:
                raise ValueError(f"{archive_path}: {member.filename} is not a non-empty regular file")
            assets.append(
                Asset(
                    archive=archive_path,
                    member_name=member.filename,
                    output_path=(
                        output_root
                        / "sentinel"
                        / "source_bands"
                        / product_name
                        / member_path.name
                    ),
                    size=member.file_size,
                    container="zip",
                )
            )
    return assets


def _copy_to_output(
    source: BinaryIO,
    output_path: Path,
    expected_size: int,
    *,
    overwrite: bool,
) -> str:
    if output_path.is_symlink():
        raise OSError(f"Refusing to write through symlink: {output_path}")
    if output_path.exists():
        if not output_path.is_file():
            raise OSError(f"Output path is not a regular file: {output_path}")
        if not overwrite:
            if output_path.stat().st_size != expected_size:
                raise FileExistsError(
                    f"Existing output has a different size: {output_path}; "
                    "rerun with --overwrite to replace it"
                )
            return "skipped (same size)"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{output_path.name}.",
        suffix=".partial",
        dir=output_path.parent,
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(file_descriptor, "wb") as destination, source:
            shutil.copyfileobj(source, destination, length=1024 * 1024)
            destination.flush()
            os.fsync(destination.fileno())
        actual_size = temporary_path.stat().st_size
        if actual_size != expected_size:
            raise OSError(
                f"Extracted size mismatch for {output_path.name}: "
                f"expected {expected_size}, received {actual_size}"
            )
        os.replace(temporary_path, output_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return "extracted"


def _extract_asset(asset: Asset, *, overwrite: bool) -> str:
    if asset.container == "tar":
        with tarfile.open(asset.archive, mode="r:*") as archive:
            member = archive.getmember(asset.member_name)
            source = archive.extractfile(member)
            if source is None:
                raise OSError(f"Unable to read TAR member {asset.member_name}")
            return _copy_to_output(
                source, asset.output_path, asset.size, overwrite=overwrite
            )

    with zipfile.ZipFile(asset.archive) as archive:
        with archive.open(asset.member_name) as source:
            return _copy_to_output(
                source, asset.output_path, asset.size, overwrite=overwrite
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
        "--landsat-archive",
        type=Path,
        action="append",
        help="Landsat TAR archive; may be supplied more than once (default: all in data/raw/landsat).",
    )
    parser.add_argument(
        "--sentinel-archive",
        type=Path,
        action="append",
        help="Sentinel SAFE ZIP archive; may be supplied more than once (default: all in data/raw/sentinel).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate archive contents and print the extraction plan without writing files.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace existing extracted outputs; source archives are never modified.",
    )
    args = parser.parse_args()

    root = args.project_root.resolve()
    landsat_paths = (
        [_project_path(root, path) for path in args.landsat_archive]
        if args.landsat_archive
        else sorted((root / "data/raw/landsat").glob("*.tar"))
    )
    sentinel_paths = (
        [_project_path(root, path) for path in args.sentinel_archive]
        if args.sentinel_archive
        else sorted((root / "data/raw/sentinel").glob("*.SAFE.zip"))
    )
    if not landsat_paths:
        parser.error("No Landsat TAR archives found or specified.")
    if not sentinel_paths:
        parser.error("No Sentinel SAFE ZIP archives found or specified.")
    missing = [path for path in landsat_paths + sentinel_paths if not path.is_file()]
    if missing:
        parser.error("Archive file(s) not found: " + ", ".join(map(str, missing)))

    output_root = root / "data/processed"
    plans: list[Asset] = []
    for path in landsat_paths:
        plans.extend(_find_landsat_assets(path, output_root))
    for path in sentinel_paths:
        plans.extend(_find_sentinel_assets(path, output_root))

    extracted = 0
    skipped = 0
    for asset in plans:
        output = asset.output_path.relative_to(root)
        if args.dry_run:
            print(f"PLAN {asset.member_name} -> {output} ({asset.size:,} bytes)")
            continue
        result = _extract_asset(asset, overwrite=args.overwrite)
        print(f"{result.upper()} {output}")
        if result == "extracted":
            extracted += 1
        else:
            skipped += 1

    if args.dry_run:
        print(f"Validated extraction plan: {len(plans)} raster assets; no files written.")
    else:
        print(f"Extraction complete: {extracted} extracted, {skipped} existing outputs reused.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
