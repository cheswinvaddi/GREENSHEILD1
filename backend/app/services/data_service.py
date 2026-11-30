"""Read existing processed products without rerunning analysis algorithms."""

from __future__ import annotations

import csv
import json
import logging
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from backend.app.core.config import Settings
from backend.app.core.errors import ProductNotFound, ProductReadError

logger = logging.getLogger("greenshield.api.data")

SUSCEPTIBILITY_CLASS_FIELDS = {
    "Very Low": ("Very Low area km2", "Very Low percent"),
    "Low": ("Low area km2", "Low percent"),
    "Moderate": ("Moderate area km2", "Moderate percent"),
    "High": ("High area km2", "High percent"),
    "Very High": ("Very High area km2", "Very High percent"),
}
SCENARIO_INTERVENTIONS = {
    "vegetation_increase",
    "builtup_to_green_space",
    "green_roofs",
    "tree_coverage",
    "green_corridors",
}


def _number(value: str, field: str, *, optional: bool = False) -> float | None:
    if not value.strip() and optional:
        return None
    try:
        return float(value)
    except ValueError as exc:
        raise ProductReadError(f"Processed product contains an invalid {field} value.") from exc


def _integer(value: str, field: str) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise ProductReadError(f"Processed product contains an invalid {field} value.") from exc


def _boolean(value: str, field: str) -> bool:
    normalized = value.strip().lower()
    if normalized not in {"true", "false"}:
        raise ProductReadError(f"Processed product contains an invalid {field} value.")
    return normalized == "true"


class ProductService:
    """Resolve and read fixed project products under the configured data directory."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.data_dir = settings.data_dir

    def _require_file(self, path: Path, label: str) -> Path:
        try:
            resolved = path.resolve(strict=True)
        except FileNotFoundError as exc:
            raise ProductNotFound(f"{label} product is not available.") from exc
        if not resolved.is_relative_to(self.data_dir.resolve()):
            raise ProductReadError(f"{label} product resolves outside the configured data directory.")
        if not resolved.is_file():
            raise ProductNotFound(f"{label} product is not available.")
        return resolved

    def _read_json(self, path: Path, label: str) -> dict[str, Any]:
        product_path = self._require_file(path, label)
        try:
            payload = json.loads(product_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.exception("Could not read JSON product=%s", label)
            raise ProductReadError(f"{label} product could not be read.") from exc
        if not isinstance(payload, dict):
            raise ProductReadError(f"{label} product has an unexpected JSON structure.")
        return payload

    def _read_csv(self, path: Path, label: str) -> list[dict[str, str]]:
        product_path = self._require_file(path, label)
        try:
            with product_path.open(newline="", encoding="utf-8") as source:
                reader = csv.DictReader(source)
                if reader.fieldnames is None:
                    raise ProductReadError(f"{label} product has no CSV header.")
                return list(reader)
        except OSError as exc:
            logger.exception("Could not read CSV product=%s", label)
            raise ProductReadError(f"{label} product could not be read.") from exc

    def heat_map_path(self, acquisition_date: date, layer: str) -> Path:
        if layer == "lst":
            folder = self.data_dir / "processed/landsat/lst"
            candidates = folder.glob("*_LST_C.tif")
            pattern = re.compile(r"_(20\d{6})_")
        else:
            folder = self.data_dir / "processed/urban_heat"
            candidates = folder.glob("heat_intensity_*.tif")
            pattern = re.compile(r"heat_intensity_(\d{4}-\d{2}-\d{2})\.tif$")
        for path in candidates:
            match = pattern.search(path.name)
            if match is None:
                continue
            found = (
                datetime.strptime(match.group(1), "%Y%m%d").date()
                if layer == "lst"
                else date.fromisoformat(match.group(1))
            )
            if found == acquisition_date:
                return self._require_file(path, f"{layer} heat map")
        raise ProductNotFound(f"No {layer} heat map is available for {acquisition_date}.")

    def land_cover_path(self) -> Path:
        return self._require_file(
            self.data_dir / "processed/land_cover/land_cover_2025-05-07.tif",
            "Land-cover",
        )

    def susceptibility_path(self, layer: str) -> Path:
        filenames = {
            "score": "susceptibility_score.tif",
            "class": "susceptibility_class.tif",
        }
        return self._require_file(
            self.data_dir / "processed/heat_susceptibility" / filenames[layer],
            f"Heat-susceptibility {layer}",
        )

    def hotspot_path(self, acquisition_date: date) -> Path:
        return self._require_file(
            self.data_dir / "processed/urban_heat" / f"hotspots_{acquisition_date.isoformat()}.tif",
            f"Hotspot raster for {acquisition_date}",
        )

    def hotspot_info(self, acquisition_date: date) -> dict[str, Any]:
        payload = self._read_json(
            self.data_dir / "processed/urban_heat/scene_statistics.json",
            "Hotspot statistics",
        )
        scenes = payload.get("scenes")
        if not isinstance(scenes, list):
            raise ProductReadError("Hotspot statistics have no scene list.")
        for scene in scenes:
            if scene.get("date") == acquisition_date.isoformat():
                return {
                    "acquisition_date": acquisition_date,
                    "valid_pixels": scene["valid_pixels"],
                    "valid_percent_of_ghmc_pixel_centers": scene[
                        "valid_percent_of_ghmc_pixel_centers"
                    ],
                    "mean_lst_c": scene["mean_c"],
                    "median_lst_c": scene["median_c"],
                    "hotspot_threshold_z": scene["hotspot_threshold_z"],
                    "hotspot_threshold_c": scene["hotspot_threshold_c"],
                    "hotspot_pixels": scene["hotspot_pixels"],
                    "hotspot_area_km2": scene["hotspot_area_km2"],
                    "hotspot_percent_of_valid_pixels": scene[
                        "hotspot_percent_of_valid_pixels"
                    ],
                    "interpretation": (
                        "Scene-relative Landsat land-surface temperature statistics; "
                        "not atmospheric air temperature."
                    ),
                }
        raise ProductNotFound(f"No hotspot statistics are available for {acquisition_date}.")

    def ward_statistics(self, ward_id: str | None) -> dict[str, Any]:
        csv_path = self.data_dir / "processed/heat_susceptibility/ward_susceptibility_summary.csv"
        rows = self._read_csv(csv_path, "Ward susceptibility statistics")
        records: list[dict[str, Any]] = []
        for row in rows:
            if ward_id is not None and row["ward_id"] != ward_id:
                continue
            class_areas: dict[str, float] = {}
            class_percentages: dict[str, float] = {}
            for class_name, (area_field, percent_field) in SUSCEPTIBILITY_CLASS_FIELDS.items():
                class_areas_km2 = _number(row[area_field], area_field)
                class_percent = _number(row[percent_field], percent_field)
                assert class_areas_km2 is not None and class_percent is not None
                class_areas[class_name] = class_areas_km2
                class_percentages[class_name] = class_percent
            record = {
                "ward_id": row["ward_id"],
                "ward_name": row["ward_name"],
                "ward_boundary_area_km2": _number(
                    row["ward_boundary_area_km2"], "ward boundary area"
                ),
                "rasterized_ward_area_km2": _number(
                    row["rasterized_ward_area_km2"], "rasterized ward area"
                ),
                "assessed_area_km2": _number(row["assessed_area_km2"], "assessed area"),
                "valid_pixel_count": _integer(row["valid_pixel_count"], "valid pixel count"),
                "data_coverage_percent_of_rasterized_ward": _number(
                    row["data_coverage_percent_of_rasterized_ward"], "data coverage"
                ),
                "coverage_percent_of_ward_polygon_area": _number(
                    row["coverage_percent_of_ward_polygon_area"], "ward coverage"
                ),
                "mean_susceptibility_score": _number(
                    row["mean_susceptibility_score"], "mean susceptibility", optional=True
                ),
                "median_susceptibility_score": _number(
                    row["median_susceptibility_score"], "median susceptibility", optional=True
                ),
                "class_areas_km2": class_areas,
                "class_percentages": class_percentages,
            }
            records.append(record)
        if ward_id is not None and not records:
            raise ProductNotFound(f"No ward statistics are available for ward_id={ward_id}.")
        return {
            "crs": "EPSG:32644",
            "resolution_m": 30.0,
            "total_wards": len(rows),
            "returned_wards": len(records),
            "wards": records,
        }

    def ward_boundaries(self) -> dict[str, Any]:
        payload = self._read_json(
            self.data_dir / "raw/boundaries/ghmc-wards.geojson",
            "GHMC ward boundaries",
        )
        if payload.get("type") != "FeatureCollection" or not isinstance(
            payload.get("features"), list
        ):
            raise ProductReadError("GHMC ward boundaries are not a GeoJSON FeatureCollection.")
        return payload

    def dashboard_summary(self) -> dict[str, Any]:
        scene_statistics = self._read_json(
            self.data_dir / "processed/urban_heat/scene_statistics.json",
            "Urban heat statistics",
        )
        susceptibility = self._read_json(
            self.data_dir / "processed/heat_susceptibility/susceptibility_summary.json",
            "Heat susceptibility summary",
        )
        land_cover = self._read_json(
            self.data_dir / "processed/land_cover/evaluation_metrics.json",
            "Land-cover evaluation summary",
        )
        cooling = self._read_json(
            self.data_dir / "processed/cooling_recommendations/cooling_dashboard.json",
            "Cooling recommendation summary",
        )
        scenarios = self._read_json(
            self.data_dir / "processed/cooling_simulation/scenario_summary.json",
            "Intervention scenario summary",
        )

        susceptibility_classes = [
            {
                "class_name": item["class_name"],
                "area_km2": item["area_km2"],
                "percent_of_assessed_area": item["percent_of_assessed_area"],
                "percent_of_study_area": item["percent_of_ghmc_polygon_area"],
            }
            for item in susceptibility["class_area"]
        ]
        land_cover_classes = [
            {
                "class_name": class_name,
                "area_km2": item["area_km2"],
                "percent_of_assessed_area": item["percent_of_classified_area"],
                "percent_of_study_area": item["percent_of_ghmc_polygon_area"],
                "reference_precision": land_cover["class_metrics"][class_name][
                    "precision"
                ],
            }
            for class_name, item in land_cover["class_area_km2_and_percentages"].items()
        ]
        acquisitions = self.list_acquisitions()
        if not acquisitions:
            raise ProductNotFound("No satellite acquisition is available.")
        latest_acquisition = max(
            date.fromisoformat(item["acquisition_date"]) for item in acquisitions
        )
        persistence = scene_statistics["persistence"]
        susceptibility_area_by_class = {
            item["class_name"]: item["area_km2"]
            for item in susceptibility_classes
        }
        interventions = cooling["interventions"]

        return {
            "study_area": susceptibility["study_area"],
            "latest_analysis_generated_at": scenarios["generated_utc"],
            "latest_satellite_acquisition": latest_acquisition,
            "total_wards": self.ward_statistics(None)["total_wards"],
            "ward_boundary_coverage_percent": susceptibility["ward_boundaries"][
                "ward_area_coverage_percent_of_ghmc"
            ],
            "persistent_hotspot_area_km2": persistence["persistent_hotspot_area_km2"],
            "persistent_hotspot_percent_of_study_area": persistence[
                "persistent_percent_of_ghmc_polygon_area"
            ],
            "susceptibility_valid_percent_of_study_area": susceptibility[
                "valid_percent_of_ghmc_polygon_area"
            ],
            "high_and_very_high_susceptibility_area_km2": (
                susceptibility_area_by_class["High"]
                + susceptibility_area_by_class["Very High"]
            ),
            "susceptibility_classes": susceptibility_classes,
            "land_cover_mapped_percent_of_study_area": land_cover[
                "mapped_coverage_percent_of_ghmc_polygon"
            ],
            "land_cover_reference_agreement": land_cover[
                "overall_accuracy_against_reference"
            ],
            "land_cover_classes": land_cover_classes,
            "cooling_recommendation_count": sum(
                item["feature_count"] for item in interventions
            ),
        }

    def ward_recommendations(self, ward_id: str | None) -> dict[str, Any]:
        rows = self._read_csv(
            self.data_dir / "processed/cooling_recommendations/ward_recommendations.csv",
            "Ward cooling recommendations",
        )
        numeric_fields = (
            "ward_boundary_area_km2",
            "assessed_area_km2",
            "high_or_very_high_area_km2",
            "persistent_heat_focus_area_km2",
            "built_up_area_km2",
            "vegetation_area_km2",
            "low_vegetation_area_km2",
            "built_up_low_vegetation_focus_area_km2",
            "high_ndbi_low_moisture_focus_area_km2",
            "waterbody_near_focus_area_km2",
            "tree_plantation_screened_area_km2",
            "green_corridor_screened_area_km2",
            "permeable_surface_screened_area_km2",
        )
        records: list[dict[str, Any]] = []
        for row in rows:
            if ward_id is not None and row["ward_id"] != ward_id:
                continue
            record: dict[str, Any] = {
                "ward_id": row["ward_id"],
                "ward_name": row["ward_name"],
                "recommended_interventions": [
                    value.strip()
                    for value in row["recommended_interventions"].split(";")
                    if value.strip()
                ],
                "priority_level": row["priority_level"],
                "estimated_intervention_area_km2": _number(
                    row["estimated_intervention_area_km2"],
                    "estimated intervention area",
                    optional=True,
                ),
                "area_qualification": row["area_qualification"],
            }
            for field in numeric_fields:
                record[field] = _number(row[field], field)
            records.append(record)
        if ward_id is not None and not records:
            raise ProductNotFound(
                f"No ward cooling recommendations are available for ward_id={ward_id}."
            )
        return {
            "total_wards": len(rows),
            "returned_wards": len(records),
            "wards": records,
        }

    def cooling_recommendations(
        self,
        ward_id: str | None,
        intervention_type: str | None,
    ) -> dict[str, Any]:
        payload = self._read_json(
            self.data_dir / "processed/cooling_recommendations/cooling_recommendations.geojson",
            "Cooling recommendations",
        )
        if payload.get("type") != "FeatureCollection" or not isinstance(
            payload.get("features"), list
        ):
            raise ProductReadError("Cooling recommendations are not a GeoJSON FeatureCollection.")
        features = payload["features"]
        if ward_id is not None:
            features = [
                feature
                for feature in features
                if feature.get("properties", {}).get("ward_id") == ward_id
            ]
        if intervention_type is not None:
            features = [
                feature
                for feature in features
                if feature.get("properties", {}).get("intervention_type") == intervention_type
            ]
        if (ward_id is not None or intervention_type is not None) and not features:
            raise ProductNotFound("No cooling recommendations match the supplied filters.")
        return {"type": "FeatureCollection", "features": features}

    def _scenario_rows(self) -> list[dict[str, str]]:
        return self._read_csv(
            self.data_dir / "processed/cooling_simulation/scenario_comparison.csv",
            "Intervention scenarios",
        )

    def _scenario(self, scenario_id: str) -> dict[str, str]:
        if not re.fullmatch(r"[a-z0-9_]+_p\d+(?:p\d+)?", scenario_id):
            raise ProductNotFound("Intervention scenario is not available.")
        for row in self._scenario_rows():
            if row["scenario_id"] == scenario_id:
                return row
        raise ProductNotFound(f"Intervention scenario {scenario_id} is not available.")

    def intervention_scenarios(
        self,
        intervention_type: str | None,
        percentage: float | None,
    ) -> dict[str, Any]:
        rows = self._scenario_rows()
        scenarios: list[dict[str, Any]] = []
        for row in rows:
            scenario_id = row["scenario_id"]
            scenario_type = scenario_id.rsplit("_p", 1)[0]
            if scenario_type not in SCENARIO_INTERVENTIONS:
                raise ProductReadError("Scenario comparison contains an unknown intervention type.")
            if intervention_type is not None and scenario_type != intervention_type:
                continue
            requested = _number(
                row["requested_percent_of_eligible"], "requested scenario percentage"
            )
            if percentage is not None and requested != percentage:
                continue
            temperature_change_estimated = _boolean(
                row["temperature_change_estimated"], "temperature-estimated flag"
            )
            if temperature_change_estimated:
                raise ProductReadError("Scenario comparison unexpectedly estimates temperature change.")
            scenarios.append(
                {
                    "scenario_id": scenario_id,
                    "intervention_type": scenario_type,
                    "intervention": row["intervention"],
                    "requested_percent_of_eligible": requested,
                    "eligible_area_km2": _number(row["eligible_area_km2"], "eligible area"),
                    "selected_area_km2": _number(row["selected_area_km2"], "selected area"),
                    "actual_coverage_percent_of_eligible": _number(
                        row["actual_coverage_percent_of_eligible"], "actual eligible coverage"
                    ),
                    "coverage_percent_of_valid_area": _number(
                        row["coverage_percent_of_valid_area"], "valid-area coverage"
                    ),
                    "cover_transition_applied": _boolean(
                        row["cover_transition_applied"], "cover-transition flag"
                    ),
                    "vegetation_area_change_km2": _number(
                        row["vegetation_area_change_km2"], "vegetation area change"
                    ),
                    "qualitative_cooling_potential": row["qualitative_cooling_potential"],
                    "temperature_change_estimated": temperature_change_estimated,
                    "raster_url": (
                        f"{self.settings.api_prefix}/intervention-scenarios/"
                        f"{scenario_id}/raster"
                    ),
                    "map_url": (
                        f"{self.settings.api_prefix}/intervention-scenarios/"
                        f"{scenario_id}/map"
                    ),
                }
            )
        if (intervention_type is not None or percentage is not None) and not scenarios:
            raise ProductNotFound("No intervention scenarios match the supplied filters.")
        summary_path = self.data_dir / "processed/cooling_simulation/scenario_summary.json"
        summary = self._read_json(summary_path, "Intervention scenario summary")
        if (
            summary.get("temperature_change_estimated") is not False
            or summary.get("temperature_change_observed") is not False
        ):
            raise ProductReadError(
                "Scenario summary contains unsupported temperature-change claims."
            )
        return {
            "scenario_count": len(scenarios),
            "temperature_change_estimated": False,
            "temperature_change_observed": False,
            "scenarios": scenarios,
        }

    def scenario_raster_path(self, scenario_id: str) -> Path:
        self._scenario(scenario_id)
        return self._require_file(
            self.data_dir / "processed/cooling_simulation/scenarios" / f"{scenario_id}.tif",
            f"Intervention scenario {scenario_id}",
        )

    def scenario_map_path(self, scenario_id: str) -> Path:
        self._scenario(scenario_id)
        return self._require_file(
            self.data_dir / "processed/cooling_simulation/maps" / f"{scenario_id}.png",
            f"Intervention scenario map {scenario_id}",
        )

    def list_acquisitions(self) -> list[dict[str, Any]]:
        acquisitions: dict[str, dict[str, Any]] = {}
        lst_dir = self.data_dir / "processed/landsat/lst"
        if lst_dir.is_dir():
            for path in sorted(lst_dir.glob("*_LST_C.tif")):
                match = re.search(r"_(20\d{6})_", path.name)
                if match is None:
                    continue
                date_text = datetime.strptime(match.group(1), "%Y%m%d").date().isoformat()
                scene_id = path.name.removesuffix("_LST_C.tif")
                spacecraft = scene_id[:4]
                satellite = {"LC08": "Landsat 8", "LC09": "Landsat 9"}.get(
                    spacecraft, "Landsat"
                )
                products = ["land_surface_temperature"]
                if (self.data_dir / f"processed/urban_heat/hotspots_{date_text}.tif").is_file():
                    products.append("hotspot_raster")
                if (
                    self.data_dir / f"processed/urban_heat/heat_intensity_{date_text}.tif"
                ).is_file():
                    products.append("heat_intensity")
                acquisitions[date_text] = {
                    "acquisition_date": date_text,
                    "satellite": satellite,
                    "scene_id": scene_id,
                    "available_products": products,
                }

        sentinel_ndvi = self.data_dir / "processed/sentinel/ndvi"
        if sentinel_ndvi.is_dir():
            for path in sorted(sentinel_ndvi.glob("*_NDVI.tif")):
                match = re.search(r"_MSIL2A_(20\d{6})T", path.name)
                if match is None:
                    continue
                date_text = datetime.strptime(match.group(1), "%Y%m%d").date().isoformat()
                stem = path.name.removesuffix("_NDVI.tif")
                products = [
                    index.lower()
                    for index in ("NDVI", "NDBI", "NDWI")
                    if (self.data_dir / f"processed/sentinel/{index.lower()}/{stem}_{index}.tif").is_file()
                ]
                if (
                    self.data_dir / f"processed/land_cover/land_cover_{date_text}.tif"
                ).is_file():
                    products.append("land_cover_classification")
                acquisitions[date_text] = {
                    "acquisition_date": date_text,
                    "satellite": "Sentinel-2B",
                    "scene_id": stem,
                    "available_products": products,
                }
        return sorted(acquisitions.values(), key=lambda item: item["acquisition_date"])
