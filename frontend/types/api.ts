import type { FeatureCollection, Geometry } from "geojson";

export type GeoFeatureCollection = FeatureCollection<
  Geometry,
  Record<string, unknown>
>;

export interface HealthResponse {
  status: "ok";
  api_version: string;
  data_directory_configured: boolean;
}

export interface Acquisition {
  acquisition_date: string;
  satellite: string;
  scene_id: string;
  available_products: string[];
}

export interface ClassArea {
  class_name: string;
  area_km2: number;
  percent_of_assessed_area: number;
  percent_of_study_area: number;
  reference_precision?: number | null;
}

export interface DashboardSummary {
  study_area: string;
  latest_analysis_generated_at: string;
  latest_satellite_acquisition: string;
  total_wards: number;
  ward_boundary_coverage_percent: number;
  persistent_hotspot_area_km2: number;
  persistent_hotspot_percent_of_study_area: number;
  susceptibility_valid_percent_of_study_area: number;
  high_and_very_high_susceptibility_area_km2: number;
  susceptibility_classes: ClassArea[];
  land_cover_mapped_percent_of_study_area: number;
  land_cover_reference_agreement: number;
  land_cover_classes: ClassArea[];
  cooling_recommendation_count: number;
}

export interface HotspotInfo {
  acquisition_date: string;
  valid_pixels: number;
  valid_percent_of_ghmc_pixel_centers: number;
  mean_lst_c: number;
  median_lst_c: number;
  hotspot_threshold_z: number;
  hotspot_threshold_c: number;
  hotspot_pixels: number;
  hotspot_area_km2: number;
  hotspot_percent_of_valid_pixels: number;
  interpretation: string;
}

export interface WardStatistic {
  ward_id: string;
  ward_name: string;
  ward_boundary_area_km2: number;
  rasterized_ward_area_km2: number;
  assessed_area_km2: number;
  valid_pixel_count: number;
  data_coverage_percent_of_rasterized_ward: number;
  coverage_percent_of_ward_polygon_area: number;
  mean_susceptibility_score: number | null;
  median_susceptibility_score: number | null;
  class_areas_km2: Record<string, number>;
  class_percentages: Record<string, number>;
}

export interface WardStatisticsResponse {
  crs: string;
  resolution_m: number;
  total_wards: number;
  returned_wards: number;
  wards: WardStatistic[];
}

export interface WardRecommendationStatistic {
  ward_id: string;
  ward_name: string;
  ward_boundary_area_km2: number;
  assessed_area_km2: number;
  high_or_very_high_area_km2: number;
  persistent_heat_focus_area_km2: number;
  built_up_area_km2: number;
  vegetation_area_km2: number;
  low_vegetation_area_km2: number;
  built_up_low_vegetation_focus_area_km2: number;
  high_ndbi_low_moisture_focus_area_km2: number;
  waterbody_near_focus_area_km2: number;
  tree_plantation_screened_area_km2: number;
  green_corridor_screened_area_km2: number;
  permeable_surface_screened_area_km2: number;
  recommended_interventions: string[];
  priority_level: string;
  estimated_intervention_area_km2: number | null;
  area_qualification: string;
}

export interface WardRecommendationStatisticsResponse {
  total_wards: number;
  returned_wards: number;
  wards: WardRecommendationStatistic[];
}

export interface Scenario {
  scenario_id: string;
  intervention_type: string;
  intervention: string;
  requested_percent_of_eligible: number;
  eligible_area_km2: number;
  selected_area_km2: number;
  actual_coverage_percent_of_eligible: number;
  coverage_percent_of_valid_area: number;
  cover_transition_applied: boolean;
  vegetation_area_change_km2: number;
  qualitative_cooling_potential: string;
  temperature_change_estimated: boolean;
  raster_url: string;
  map_url: string;
}

export interface ScenarioCatalog {
  scenario_count: number;
  temperature_change_estimated: false;
  temperature_change_observed: false;
  scenarios: Scenario[];
}

export interface DatabasePage<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface DatabaseWard {
  ward_id: string;
  ward_name: string;
  area_km2: number;
  geometry: Geometry;
  created_at: string;
}

export interface DatabaseSusceptibility {
  ward_id: string;
  susceptibility_score: number | null;
  susceptibility_category: string | null;
  category_basis: string;
  created_at: string;
}

export interface DatabaseHeatStatistic {
  ward_id: string;
  acquisition_date: string;
  satellite_name: string;
  sensor_name: string;
  mean_lst: number | null;
  min_lst: number | null;
  max_lst: number | null;
  hotspot_area_km2: number | null;
  created_at: string;
}

export interface DatabaseRecommendation {
  id: number;
  ward_id: string | null;
  source_ward_id: string | null;
  intervention_type: string;
  priority_level: string;
  supporting_indicators: Record<string, unknown>;
  geometry: Geometry;
  screened_area_km2: number | null;
  created_at: string;
}

export interface DatabaseScenario {
  scenario_id: string;
  intervention_type: string;
  requested_percentage: number | null;
  selected_area_km2: number | null;
  actual_coverage_percentage: number | null;
  temperature_change_estimated: boolean;
  created_at: string;
}

export interface RasterWindow {
  data: ArrayBuffer;
  width: number;
  height: number;
  crs: string;
}

export type RasterProductLayer =
  | "lst"
  | "intensity"
  | "hotspots"
  | "land_cover"
  | "susceptibility";

export interface GeographicBounds {
  west: number;
  south: number;
  east: number;
  north: number;
}
