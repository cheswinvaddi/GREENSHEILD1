from __future__ import annotations

import csv
import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from typing import Generator
from unittest.mock import patch

import numpy as np
import rasterio
from fastapi.testclient import TestClient
from rasterio.transform import from_origin
from rasterio.warp import transform_bounds

from backend.app.core.config import Settings
from backend.app.main import create_app


class BackendApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.project_root = Path(self.temporary_directory.name)
        self.data_dir = self.project_root / "data"
        self._create_products()
        settings = Settings(
            project_root=self.project_root,
            data_dir=self.data_dir,
            cors_origins=("https://client.test",),
            max_raster_pixels=50,
        )
        self.client = TestClient(create_app(settings))

    def tearDown(self) -> None:
        self.client.close()
        self.temporary_directory.cleanup()

    def _raster(self, relative_path: str, *, count: int = 1) -> None:
        path = self.data_dir / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        values = np.arange(count * 64, dtype=np.uint8).reshape(count, 8, 8)
        with rasterio.open(
            path,
            "w",
            driver="GTiff",
            width=8,
            height=8,
            count=count,
            dtype="uint8",
            crs="EPSG:32644",
            transform=from_origin(500000, 2000000, 30, 30),
            nodata=255,
        ) as dataset:
            dataset.write(values)
            for index in range(1, count + 1):
                dataset.set_band_description(index, f"band_{index}")

    def _create_products(self) -> None:
        landsat_scene = (
            "LC08_L2SP_144048_20250414_20250424_02_T1"
            "_LST_C.tif"
        )
        self._raster(f"processed/landsat/lst/{landsat_scene}")
        self._raster("processed/urban_heat/heat_intensity_2025-04-14.tif")
        self._raster("processed/urban_heat/hotspots_2025-04-14.tif")
        self._raster("processed/land_cover/land_cover_2025-05-07.tif")
        self._raster("processed/heat_susceptibility/susceptibility_score.tif")
        self._raster("processed/heat_susceptibility/susceptibility_class.tif")
        self._raster("processed/cooling_simulation/scenarios/green_roofs_p10.tif", count=4)
        for index in ("ndvi", "ndbi", "ndwi"):
            (self.data_dir / f"processed/sentinel/{index}").mkdir(
                parents=True,
                exist_ok=True,
            )
        sentinel_stem = (
            "S2B_MSIL2A_20250507T050659_N0511_R019_T44QKE_"
            "20250507T074549.SAFE"
        )
        for index in ("NDVI", "NDBI", "NDWI"):
            (self.data_dir / f"processed/sentinel/{index.lower()}/{sentinel_stem}_{index}.tif").touch()

        scene_stats = {
            "scenes": [
                {
                    "date": "2025-04-14",
                    "valid_pixels": 64,
                    "valid_percent_of_ghmc_pixel_centers": 95.0,
                    "mean_c": 41.0,
                    "median_c": 41.5,
                    "hotspot_threshold_z": 1.0,
                    "hotspot_threshold_c": 44.0,
                    "hotspot_pixels": 8,
                    "hotspot_area_km2": 0.0072,
                    "hotspot_percent_of_valid_pixels": 12.5,
                }
            ],
            "persistence": {
                "persistent_hotspot_area_km2": 0.001,
                "persistent_percent_of_ghmc_polygon_area": 0.1,
            },
        }
        stats_path = self.data_dir / "processed/urban_heat/scene_statistics.json"
        stats_path.parent.mkdir(parents=True, exist_ok=True)
        stats_path.write_text(json.dumps(scene_stats), encoding="utf-8")

        ward_path = (
            self.data_dir
            / "processed/heat_susceptibility/ward_susceptibility_summary.csv"
        )
        ward_path.parent.mkdir(parents=True, exist_ok=True)
        with ward_path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(
                output,
                fieldnames=[
                    "ward_id",
                    "ward_name",
                    "ward_boundary_area_km2",
                    "rasterized_ward_area_km2",
                    "assessed_area_km2",
                    "valid_pixel_count",
                    "data_coverage_percent_of_rasterized_ward",
                    "coverage_percent_of_ward_polygon_area",
                    "mean_susceptibility_score",
                    "median_susceptibility_score",
                    "Very Low area km2",
                    "Low area km2",
                    "Moderate area km2",
                    "High area km2",
                    "Very High area km2",
                    "Very Low percent",
                    "Low percent",
                    "Moderate percent",
                    "High percent",
                    "Very High percent",
                ],
            )
            writer.writeheader()
            writer.writerow(
                {
                    "ward_id": "ward-1",
                    "ward_name": "Test Ward",
                    "ward_boundary_area_km2": "1.0",
                    "rasterized_ward_area_km2": "1.0",
                    "assessed_area_km2": "0.9",
                    "valid_pixel_count": "1000",
                    "data_coverage_percent_of_rasterized_ward": "90",
                    "coverage_percent_of_ward_polygon_area": "90",
                    "mean_susceptibility_score": "0.5",
                    "median_susceptibility_score": "0.45",
                    "Very Low area km2": "0.1",
                    "Low area km2": "0.2",
                    "Moderate area km2": "0.3",
                    "High area km2": "0.2",
                    "Very High area km2": "0.1",
                    "Very Low percent": "11.1",
                    "Low percent": "22.2",
                    "Moderate percent": "33.3",
                    "High percent": "22.2",
                    "Very High percent": "11.1",
                }
            )
        recommendation_ward_path = (
            self.data_dir
            / "processed/cooling_recommendations/ward_recommendations.csv"
        )
        recommendation_ward_path.parent.mkdir(parents=True, exist_ok=True)
        with recommendation_ward_path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(
                output,
                fieldnames=[
                    "ward_id",
                    "ward_name",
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
                    "recommended_interventions",
                    "priority_level",
                    "estimated_intervention_area_km2",
                    "area_qualification",
                ],
            )
            writer.writeheader()
            writer.writerow(
                {
                    "ward_id": "ward-1",
                    "ward_name": "Test Ward",
                    "ward_boundary_area_km2": "1.0",
                    "assessed_area_km2": "0.9",
                    "high_or_very_high_area_km2": "0.3",
                    "persistent_heat_focus_area_km2": "0.2",
                    "built_up_area_km2": "0.5",
                    "vegetation_area_km2": "0.2",
                    "low_vegetation_area_km2": "0.4",
                    "built_up_low_vegetation_focus_area_km2": "0.1",
                    "high_ndbi_low_moisture_focus_area_km2": "0.0",
                    "waterbody_near_focus_area_km2": "0.0",
                    "tree_plantation_screened_area_km2": "0.1",
                    "green_corridor_screened_area_km2": "0.1",
                    "permeable_surface_screened_area_km2": "0.0",
                    "recommended_interventions": "Tree plantation; Green roofs",
                    "priority_level": "P2 — elevated screening priority",
                    "estimated_intervention_area_km2": "",
                    "area_qualification": "Screened evidence only.",
                }
            )

        recommendations = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [77.0, 17.0],
                                [77.1, 17.0],
                                [77.1, 17.1],
                                [77.0, 17.0],
                            ]
                        ],
                    },
                    "properties": {
                        "ward_id": "ward-1",
                        "intervention_type": "tree_plantation",
                        "site_availability_confirmed": False,
                        "estimated_intervention_area_km2": None,
                    },
                },
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [77.05, 17.05]},
                    "properties": {
                        "ward_id": "ward-2",
                        "intervention_type": "green_roofs",
                        "site_availability_confirmed": False,
                        "estimated_intervention_area_km2": None,
                    },
                },
            ],
        }
        recommendation_path = (
            self.data_dir
            / "processed/cooling_recommendations/cooling_recommendations.geojson"
        )
        recommendation_path.parent.mkdir(parents=True, exist_ok=True)
        recommendation_path.write_text(json.dumps(recommendations), encoding="utf-8")

        scenario_path = (
            self.data_dir / "processed/cooling_simulation/scenario_comparison.csv"
        )
        scenario_path.parent.mkdir(parents=True, exist_ok=True)
        with scenario_path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(
                output,
                fieldnames=[
                    "scenario_id",
                    "scenario_geotiff_path",
                    "scenario_map_path",
                    "intervention",
                    "requested_percent_of_eligible",
                    "eligible_area_km2",
                    "selected_area_km2",
                    "actual_coverage_percent_of_eligible",
                    "coverage_percent_of_valid_area",
                    "cover_transition_applied",
                    "vegetation_area_change_km2",
                    "qualitative_cooling_potential",
                    "temperature_change_estimated",
                ],
            )
            writer.writeheader()
            writer.writerow(
                {
                    "scenario_id": "green_roofs_p10",
                    "scenario_geotiff_path": (
                        "data/processed/cooling_simulation/scenarios/green_roofs_p10.tif"
                    ),
                    "scenario_map_path": (
                        "data/processed/cooling_simulation/maps/green_roofs_p10.png"
                    ),
                    "intervention": "Introduce green roofs",
                    "requested_percent_of_eligible": "10.00",
                    "eligible_area_km2": "2.0",
                    "selected_area_km2": "0.2",
                    "actual_coverage_percent_of_eligible": "10.0",
                    "coverage_percent_of_valid_area": "1.0",
                    "cover_transition_applied": "False",
                    "vegetation_area_change_km2": "0.0",
                    "qualitative_cooling_potential": "Potential only",
                    "temperature_change_estimated": "False",
                }
            )
        (self.data_dir / "processed/cooling_simulation/maps").mkdir(
            parents=True,
            exist_ok=True,
        )
        (self.data_dir / "processed/cooling_simulation/maps/green_roofs_p10.png").write_bytes(
            b"test-image"
        )
        summary_path = (
            self.data_dir / "processed/cooling_simulation/scenario_summary.json"
        )
        summary_path.write_text(
            json.dumps(
                {
                    "generated_utc": "2025-05-08T10:00:00+00:00",
                    "temperature_change_estimated": False,
                    "temperature_change_observed": False,
                }
            ),
            encoding="utf-8",
        )
        boundary_path = self.data_dir / "raw/boundaries/ghmc-wards.geojson"
        boundary_path.parent.mkdir(parents=True, exist_ok=True)
        boundary_path.write_text(
            json.dumps(
                {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": {
                                "type": "Polygon",
                                "coordinates": [[[78, 17], [78.1, 17], [78.1, 17.1], [78, 17]]],
                            },
                            "properties": {"name": "Test Ward", "ward_id": "ward-1"},
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        susceptibility_summary_path = (
            self.data_dir / "processed/heat_susceptibility/susceptibility_summary.json"
        )
        susceptibility_summary_path.write_text(
            json.dumps(
                {
                    "study_area": "GHMC, Hyderabad",
                    "ward_boundaries": {"ward_area_coverage_percent_of_ghmc": 90.0},
                    "valid_percent_of_ghmc_polygon_area": 95.0,
                    "class_area": [
                        {
                            "class_name": name,
                            "area_km2": area,
                            "percent_of_assessed_area": percent,
                            "percent_of_ghmc_polygon_area": percent,
                        }
                        for name, area, percent in [
                            ("Very Low", 0.1, 10.0),
                            ("Low", 0.2, 20.0),
                            ("Moderate", 0.3, 30.0),
                            ("High", 0.2, 20.0),
                            ("Very High", 0.1, 10.0),
                        ]
                    ],
                }
            ),
            encoding="utf-8",
        )
        land_cover_summary_path = (
            self.data_dir / "processed/land_cover/evaluation_metrics.json"
        )
        land_cover_summary_path.write_text(
            json.dumps(
                {
                    "mapped_coverage_percent_of_ghmc_polygon": 92.0,
                    "overall_accuracy_against_reference": 0.65,
                    "class_metrics": {
                        "Built-up": {"precision": 0.9},
                        "Vegetation": {"precision": 0.7},
                    },
                    "class_area_km2_and_percentages": {
                        "Built-up": {
                            "area_km2": 1.0,
                            "percent_of_classified_area": 50.0,
                            "percent_of_ghmc_polygon_area": 45.0,
                        },
                        "Vegetation": {
                            "area_km2": 0.5,
                            "percent_of_classified_area": 25.0,
                            "percent_of_ghmc_polygon_area": 22.5,
                        },
                    },
                }
            ),
            encoding="utf-8",
        )
        cooling_summary_path = (
            self.data_dir / "processed/cooling_recommendations/cooling_dashboard.json"
        )
        cooling_summary_path.write_text(
            json.dumps({"interventions": [{"feature_count": 2}]}),
            encoding="utf-8",
        )

    @contextmanager
    def _read_response_raster(
        self,
        response,
    ) -> Generator[rasterio.io.DatasetReader, None, None]:
        from rasterio.io import MemoryFile

        with MemoryFile(response.content) as memory_file:
            with memory_file.open() as dataset:
                yield dataset

    def test_docs_and_health_endpoints(self) -> None:
        self.assertEqual(self.client.get("/docs").status_code, 200)
        response = self.client.get("/api/v1/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertTrue(response.json()["data_directory_configured"])

    def test_database_routes_require_database_configuration(self) -> None:
        response = self.client.get("/api/v1/db/wards")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "Database access is not configured.")

    def test_cors_is_configurable(self) -> None:
        response = self.client.get(
            "/api/v1/health",
            headers={"Origin": "https://client.test"},
        )
        self.assertEqual(response.headers["access-control-allow-origin"], "https://client.test")

    def test_raster_window_metadata_is_exposed_to_browser_clients(self) -> None:
        response = self.client.get(
            "/api/v1/heat-maps/2025-04-14",
            params={
                "col_off": 0,
                "row_off": 0,
                "width": 2,
                "height": 2,
                "layer": "lst",
            },
            headers={"Origin": "http://localhost:3000"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        exposed = response.headers["access-control-expose-headers"]
        self.assertIn("X-Raster-CRS", exposed)
        self.assertIn("X-Raster-Width", exposed)
        self.assertIn("X-Raster-Height", exposed)

    def test_environment_paths_resolve_relative_to_project_and_blank_uses_default(self) -> None:
        with patch.dict(
            os.environ,
            {
                "GREENSHIELD_PROJECT_ROOT": str(self.project_root),
                "GREENSHIELD_DATA_DIR": "",
            },
            clear=True,
        ):
            settings = Settings.from_environment()
        self.assertEqual(settings.data_dir, (self.project_root / "data").resolve())

    def test_acquisitions_include_landsat_and_sentinel_dates(self) -> None:
        response = self.client.get("/api/v1/acquisitions")
        self.assertEqual(response.status_code, 200)
        acquisitions = {row["acquisition_date"]: row for row in response.json()}
        self.assertEqual(set(acquisitions), {"2025-04-14", "2025-05-07"})
        self.assertIn("land_surface_temperature", acquisitions["2025-04-14"]["available_products"])
        self.assertEqual(acquisitions["2025-05-07"]["satellite"], "Sentinel-2B")
        self.assertIn("ndvi", acquisitions["2025-05-07"]["available_products"])

    def test_dashboard_summary_and_ward_boundaries_use_processed_products(self) -> None:
        summary = self.client.get("/api/v1/dashboard/summary")
        self.assertEqual(summary.status_code, 200, summary.text)
        self.assertEqual(summary.json()["total_wards"], 1)
        self.assertEqual(summary.json()["persistent_hotspot_area_km2"], 0.001)
        self.assertAlmostEqual(
            summary.json()["high_and_very_high_susceptibility_area_km2"],
            0.3,
        )
        self.assertEqual(summary.json()["cooling_recommendation_count"], 2)

        boundaries = self.client.get("/api/v1/wards/boundaries")
        self.assertEqual(boundaries.status_code, 200, boundaries.text)
        self.assertEqual(boundaries.headers["content-type"], "application/geo+json")
        self.assertEqual(len(boundaries.json()["features"]), 1)

    def test_heat_map_returns_a_geotiff_pixel_window(self) -> None:
        response = self.client.get(
            "/api/v1/heat-maps/2025-04-14",
            params={"col_off": 2, "row_off": 3, "width": 2, "height": 2},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "image/tiff")
        with self._read_response_raster(response) as dataset:
            self.assertEqual((dataset.width, dataset.height), (2, 2))
            self.assertEqual(dataset.crs.to_epsg(), 32644)
            np.testing.assert_array_equal(dataset.read(1), np.array([[26, 27], [34, 35]], dtype=np.uint8))

    def test_geographic_bbox_and_raster_layer_routes(self) -> None:
        bbox = transform_bounds(
            "EPSG:32644",
            "EPSG:4326",
            500030,
            1999820,
            500090,
            1999880,
        )
        response = self.client.get(
            "/api/v1/heat-maps/2025-04-14",
            params={
                **dict(zip(("west", "south", "east", "north"), bbox, strict=True)),
                "layer": "lst",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        with self._read_response_raster(response) as dataset:
            self.assertGreater(dataset.width, 0)
            self.assertGreater(dataset.height, 0)
        response = self.client.get("/api/v1/heat-susceptibility/score", params={
            "col_off": 0, "row_off": 0, "width": 2, "height": 2
        })
        self.assertEqual(response.status_code, 200)

    def test_incomplete_bounds_are_rejected(self) -> None:
        response = self.client.get("/api/v1/land-cover", params={"width": 2})
        self.assertEqual(response.status_code, 422)

    def test_raster_window_size_and_bounds_are_limited(self) -> None:
        too_large = self.client.get("/api/v1/land-cover")
        self.assertEqual(too_large.status_code, 413)
        outside = self.client.get(
            "/api/v1/land-cover",
            params={"col_off": 50, "row_off": 50, "width": 2, "height": 2},
        )
        self.assertEqual(outside.status_code, 416)

    def test_hotspot_raster_and_statistics(self) -> None:
        raster = self.client.get(
            "/api/v1/hotspots/2025-04-14",
            params={"col_off": 0, "row_off": 0, "width": 2, "height": 2},
        )
        info = self.client.get("/api/v1/hotspots/2025-04-14/info")
        self.assertEqual(raster.status_code, 200)
        self.assertEqual(info.status_code, 200)
        self.assertEqual(info.json()["hotspot_pixels"], 8)
        self.assertIn("not atmospheric air temperature", info.json()["interpretation"])

    def test_ward_statistics_can_be_filtered(self) -> None:
        response = self.client.get("/api/v1/wards/statistics", params={"ward_id": "ward-1"})
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["returned_wards"], 1)
        self.assertEqual(payload["wards"][0]["class_areas_km2"]["High"], 0.2)
        missing = self.client.get("/api/v1/wards/statistics", params={"ward_id": "unknown"})
        self.assertEqual(missing.status_code, 404)

    def test_ward_recommendation_statistics_are_available(self) -> None:
        response = self.client.get(
            "/api/v1/wards/recommendations",
            params={"ward_id": "ward-1"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["returned_wards"], 1)
        ward = payload["wards"][0]
        self.assertEqual(ward["recommended_interventions"], ["Tree plantation", "Green roofs"])
        self.assertIsNone(ward["estimated_intervention_area_km2"])

    def test_recommendations_are_valid_geojson_and_filterable(self) -> None:
        response = self.client.get(
            "/api/v1/cooling-recommendations",
            params={"ward_id": "ward-1", "intervention_type": "tree_plantation"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers["content-type"], "application/geo+json")
        payload = response.json()
        self.assertEqual(payload["type"], "FeatureCollection")
        self.assertEqual(len(payload["features"]), 1)
        self.assertEqual(payload["features"][0]["properties"]["ward_id"], "ward-1")

    def test_scenario_catalog_and_raster_endpoints(self) -> None:
        response = self.client.get(
            "/api/v1/intervention-scenarios",
            params={"intervention_type": "green_roofs", "percentage": 10},
        )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["scenario_count"], 1)
        self.assertFalse(payload["temperature_change_estimated"])
        self.assertEqual(payload["scenarios"][0]["scenario_id"], "green_roofs_p10")
        raster = self.client.get(
            "/api/v1/intervention-scenarios/green_roofs_p10/raster",
            params={"col_off": 0, "row_off": 0, "width": 2, "height": 2},
        )
        self.assertEqual(raster.status_code, 200)
        self.assertEqual(raster.headers["x-raster-crs"], "EPSG:32644")
        image = self.client.get("/api/v1/intervention-scenarios/green_roofs_p10/map")
        self.assertEqual(image.status_code, 200)
        missing = self.client.get(
            "/api/v1/intervention-scenarios/not_a_scenario/raster",
        )
        self.assertEqual(missing.status_code, 404)

    def test_scenario_links_follow_configured_api_prefix(self) -> None:
        settings = Settings(
            project_root=self.project_root,
            data_dir=self.data_dir,
            api_prefix="/v2",
            max_raster_pixels=50,
        )
        with TestClient(create_app(settings)) as client:
            response = client.get("/v2/intervention-scenarios")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["scenarios"][0]["raster_url"].startswith("/v2/"))

    def test_missing_products_return_404(self) -> None:
        response = self.client.get(
            "/api/v1/heat-maps/2025-04-22",
            params={"col_off": 0, "row_off": 0, "width": 1, "height": 1},
        )
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
