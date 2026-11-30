"""Pydantic query model for bounded raster reads."""

from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RasterSubset(BaseModel):
    """Optional integer pixel window or WGS84 bounding box for a raster read."""

    model_config = ConfigDict(extra="forbid")

    col_off: int | None = Field(default=None, ge=0, description="Pixel column offset.")
    row_off: int | None = Field(default=None, ge=0, description="Pixel row offset.")
    width: int | None = Field(default=None, gt=0, description="Window width in pixels.")
    height: int | None = Field(default=None, gt=0, description="Window height in pixels.")
    west: float | None = Field(default=None, ge=-180, le=180, description="WGS84 west.")
    south: float | None = Field(default=None, ge=-90, le=90, description="WGS84 south.")
    east: float | None = Field(default=None, ge=-180, le=180, description="WGS84 east.")
    north: float | None = Field(default=None, ge=-90, le=90, description="WGS84 north.")

    @model_validator(mode="after")
    def validate_subset(self) -> RasterSubset:
        pixel_fields = (self.col_off, self.row_off, self.width, self.height)
        geographic_fields = (self.west, self.south, self.east, self.north)
        has_pixel = any(value is not None for value in pixel_fields)
        has_geographic = any(value is not None for value in geographic_fields)

        if has_pixel and not all(value is not None for value in pixel_fields):
            raise ValueError("col_off, row_off, width, and height must be supplied together.")
        if has_geographic and not all(value is not None for value in geographic_fields):
            raise ValueError("west, south, east, and north must be supplied together.")
        if has_pixel and has_geographic:
            raise ValueError("Supply either a pixel window or a geographic bbox, not both.")
        if has_geographic:
            coordinates = (self.west, self.south, self.east, self.north)
            if not all(math.isfinite(value) for value in coordinates if value is not None):
                raise ValueError("Bounding-box coordinates must be finite.")
            if self.west >= self.east or self.south >= self.north:
                raise ValueError("Bounding-box west/south must be less than east/north.")
        return self

    @property
    def has_pixel_window(self) -> bool:
        return self.col_off is not None

    @property
    def has_geographic_bounds(self) -> bool:
        return self.west is not None
