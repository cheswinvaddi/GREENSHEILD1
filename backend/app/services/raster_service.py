"""Efficient bounded GeoTIFF reads and in-memory window responses."""

from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Any

import rasterio
from rasterio.errors import RasterioIOError
from rasterio.io import MemoryFile
from rasterio.windows import Window, from_bounds
from rasterio.warp import transform_bounds

from backend.app.core.config import Settings
from backend.app.core.errors import (
    ProductNotFound,
    ProductReadError,
    RasterWindowOutOfBounds,
    RasterWindowTooLarge,
)
from backend.app.schemas.raster import RasterSubset

logger = logging.getLogger("greenshield.api.raster")


class RasterService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _window(self, dataset: rasterio.io.DatasetReader, subset: RasterSubset) -> Window:
        if subset.has_pixel_window:
            assert (
                subset.col_off is not None
                and subset.row_off is not None
                and subset.width is not None
                and subset.height is not None
            )
            requested_col = subset.col_off
            requested_row = subset.row_off
            requested_width = subset.width
            requested_height = subset.height
        elif subset.has_geographic_bounds:
            if dataset.crs is None:
                raise ProductReadError("Raster has no CRS for geographic window conversion.")
            assert (
                subset.west is not None
                and subset.south is not None
                and subset.east is not None
                and subset.north is not None
            )
            left, bottom, right, top = transform_bounds(
                "EPSG:4326",
                dataset.crs,
                subset.west,
                subset.south,
                subset.east,
                subset.north,
                densify_pts=21,
            )
            candidate = from_bounds(
                left,
                bottom,
                right,
                top,
                transform=dataset.transform,
            )
            requested_col = math.floor(candidate.col_off)
            requested_row = math.floor(candidate.row_off)
            end_col = math.ceil(candidate.col_off + candidate.width)
            end_row = math.ceil(candidate.row_off + candidate.height)
            requested_width = end_col - requested_col
            requested_height = end_row - requested_row
        else:
            requested_col = 0
            requested_row = 0
            requested_width = dataset.width
            requested_height = dataset.height

        col_start = max(0, requested_col)
        row_start = max(0, requested_row)
        col_end = min(dataset.width, requested_col + requested_width)
        row_end = min(dataset.height, requested_row + requested_height)
        if col_start >= col_end or row_start >= row_end:
            raise RasterWindowOutOfBounds("Requested raster window does not intersect this product.")
        return Window(
            col_off=col_start,
            row_off=row_start,
            width=col_end - col_start,
            height=row_end - row_start,
        )

    def read_window(
        self,
        path: Path,
        subset: RasterSubset,
    ) -> tuple[bytes, dict[str, Any]]:
        if not path.is_file():
            raise ProductNotFound("Requested raster product is not available.")
        try:
            with rasterio.open(path) as dataset:
                if dataset.crs is None:
                    raise ProductReadError("Raster product has no CRS.")
                window = self._window(dataset, subset)
                pixel_count = int(window.width * window.height)
                if pixel_count > self.settings.max_raster_pixels:
                    raise RasterWindowTooLarge(
                        "Requested raster window exceeds the configured pixel limit."
                    )
                values = dataset.read(window=window)
                profile = dataset.profile.copy()
                profile.update(
                    width=int(window.width),
                    height=int(window.height),
                    transform=dataset.window_transform(window),
                    compress="DEFLATE",
                )
                descriptions = dataset.descriptions
                tags = dataset.tags()
                metadata = {
                    "filename": f"{path.stem}_window.tif",
                    "crs": dataset.crs.to_string() if dataset.crs else "unknown",
                    "width": int(window.width),
                    "height": int(window.height),
                    "window": json.dumps(
                        {
                            "col_off": int(window.col_off),
                            "row_off": int(window.row_off),
                            "width": int(window.width),
                            "height": int(window.height),
                        },
                        separators=(",", ":"),
                    ),
                }
        except (RasterioIOError, OSError) as exc:
            logger.exception("Could not read raster product=%s", path.name)
            raise ProductReadError("Requested raster product could not be read.") from exc

        try:
            with MemoryFile() as memory_file:
                with memory_file.open(**profile) as output:
                    output.write(values)
                    for band_index, description in enumerate(descriptions, start=1):
                        if description:
                            output.set_band_description(band_index, description)
                    output.update_tags(**tags)
                payload = memory_file.read()
        except (RasterioIOError, OSError) as exc:
            logger.exception("Could not serialize raster window product=%s", path.name)
            raise ProductReadError("Requested raster window could not be serialized.") from exc
        return payload, metadata
