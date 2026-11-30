"""Request and response models for database-backed geospatial endpoints."""

from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

T = TypeVar("T")


class SpatialBounds(BaseModel):
    """Optional WGS84 bbox; when given, all four coordinates are required."""

    west: float | None = Field(default=None, ge=-180, le=180)
    south: float | None = Field(default=None, ge=-90, le=90)
    east: float | None = Field(default=None, ge=-180, le=180)
    north: float | None = Field(default=None, ge=-90, le=90)

    @model_validator(mode="after")
    def validate_bounds(self) -> SpatialBounds:
        values = (self.west, self.south, self.east, self.north)
        if any(value is not None for value in values) and not all(
            value is not None for value in values
        ):
            raise ValueError("west, south, east, and north must be supplied together.")
        if all(value is not None for value in values):
            if not all(math.isfinite(value) for value in values if value is not None):
                raise ValueError("Bounding-box coordinates must be finite.")
            if self.west >= self.east or self.south >= self.north:
                raise ValueError("west/south must be less than east/north.")
        return self

    @property
    def is_set(self) -> bool:
        return self.west is not None


class DatabasePage(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class DatabaseWard(BaseModel):
    ward_id: str
    ward_name: str
    area_km2: float
    geometry: dict[str, Any]
    created_at: datetime


class DatabaseHeatStatistic(BaseModel):
    ward_id: str
    acquisition_date: date
    satellite_name: str
    sensor_name: str
    mean_lst: float | None
    min_lst: float | None
    max_lst: float | None
    hotspot_area_km2: float | None
    created_at: datetime


class DatabaseLandCoverStatistic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ward_id: str
    built_up_area_km2: float | None
    vegetation_area_km2: float | None
    water_area_km2: float | None
    bare_land_area_km2: float | None
    agricultural_area_km2: float | None
    created_at: datetime


class DatabaseSusceptibility(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    ward_id: str
    susceptibility_score: float | None
    susceptibility_category: str | None
    category_basis: str = "largest reported susceptibility class area"
    created_at: datetime


class DatabaseRecommendation(BaseModel):
    id: int
    ward_id: str | None
    source_ward_id: str | None
    intervention_type: str
    priority_level: str
    supporting_indicators: dict[str, Any]
    geometry: dict[str, Any]
    screened_area_km2: float | None
    created_at: datetime


class DatabaseScenario(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    scenario_id: str
    intervention_type: str
    requested_percentage: float | None
    selected_area_km2: float | None
    actual_coverage_percentage: float | None
    temperature_change_estimated: bool
    created_at: datetime
