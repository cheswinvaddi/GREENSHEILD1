"""Pydantic response schemas for GREEN SHIELD products."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class HealthResponse(BaseModel):
    status: Literal["ok"]
    api_version: str
    data_directory_configured: bool


class AcquisitionInfo(BaseModel):
    acquisition_date: date
    satellite: str
    scene_id: str
    available_products: list[str]


class DashboardClassArea(BaseModel):
    class_name: str
    area_km2: float
    percent_of_assessed_area: float
    percent_of_study_area: float
    reference_precision: float | None = None


class DashboardSummary(BaseModel):
    study_area: str
    latest_analysis_generated_at: datetime
    latest_satellite_acquisition: date
    total_wards: int
    ward_boundary_coverage_percent: float
    persistent_hotspot_area_km2: float
    persistent_hotspot_percent_of_study_area: float
    susceptibility_valid_percent_of_study_area: float
    high_and_very_high_susceptibility_area_km2: float
    susceptibility_classes: list[DashboardClassArea]
    land_cover_mapped_percent_of_study_area: float
    land_cover_reference_agreement: float
    land_cover_classes: list[DashboardClassArea]
    cooling_recommendation_count: int


class HotspotInfo(BaseModel):
    acquisition_date: date
    valid_pixels: int
    valid_percent_of_ghmc_pixel_centers: float
    mean_lst_c: float
    median_lst_c: float
    hotspot_threshold_z: float
    hotspot_threshold_c: float
    hotspot_pixels: int
    hotspot_area_km2: float
    hotspot_percent_of_valid_pixels: float
    interpretation: str


class WardStatistic(BaseModel):
    ward_id: str
    ward_name: str
    ward_boundary_area_km2: float
    rasterized_ward_area_km2: float
    assessed_area_km2: float
    valid_pixel_count: int
    data_coverage_percent_of_rasterized_ward: float
    coverage_percent_of_ward_polygon_area: float
    mean_susceptibility_score: float | None
    median_susceptibility_score: float | None
    class_areas_km2: dict[str, float]
    class_percentages: dict[str, float]


class WardStatisticsResponse(BaseModel):
    crs: str
    resolution_m: float
    total_wards: int
    returned_wards: int
    wards: list[WardStatistic]


class WardRecommendationStatistic(BaseModel):
    ward_id: str
    ward_name: str
    ward_boundary_area_km2: float
    assessed_area_km2: float
    high_or_very_high_area_km2: float
    persistent_heat_focus_area_km2: float
    built_up_area_km2: float
    vegetation_area_km2: float
    low_vegetation_area_km2: float
    built_up_low_vegetation_focus_area_km2: float
    high_ndbi_low_moisture_focus_area_km2: float
    waterbody_near_focus_area_km2: float
    tree_plantation_screened_area_km2: float
    green_corridor_screened_area_km2: float
    permeable_surface_screened_area_km2: float
    recommended_interventions: list[str]
    priority_level: str
    estimated_intervention_area_km2: float | None
    area_qualification: str


class WardRecommendationStatisticsResponse(BaseModel):
    total_wards: int
    returned_wards: int
    wards: list[WardRecommendationStatistic]


class GeoJSONGeometry(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: Literal[
        "Point",
        "MultiPoint",
        "LineString",
        "MultiLineString",
        "Polygon",
        "MultiPolygon",
        "GeometryCollection",
    ]
    coordinates: Any | None = None
    geometries: list[GeoJSONGeometry] | None = None


class GeoJSONFeature(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: Literal["Feature"]
    geometry: GeoJSONGeometry | None
    properties: dict[str, Any] | None
    id: str | int | None = None


class FeatureCollection(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: Literal["FeatureCollection"]
    features: list[GeoJSONFeature]


class ScenarioInfo(BaseModel):
    scenario_id: str
    intervention_type: str
    intervention: str
    requested_percent_of_eligible: float
    eligible_area_km2: float
    selected_area_km2: float
    actual_coverage_percent_of_eligible: float
    coverage_percent_of_valid_area: float
    cover_transition_applied: bool
    vegetation_area_change_km2: float
    qualitative_cooling_potential: str
    temperature_change_estimated: bool
    raster_url: str
    map_url: str


class ScenarioCatalog(BaseModel):
    scenario_count: int
    temperature_change_estimated: Literal[False]
    temperature_change_observed: Literal[False]
    scenarios: list[ScenarioInfo]
