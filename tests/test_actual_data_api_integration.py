from __future__ import annotations

import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
TEST_ORIGIN = "http://127.0.0.1:3100"
LANDSAT_DATES = ("2025-04-14", "2025-04-22", "2025-04-30", "2025-05-08")


class ActualDataAPIIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not any((DATA_DIR / "processed/landsat/lst").glob("*_LST_C.tif")):
            raise unittest.SkipTest(
                "Processed scientific rasters are intentionally untracked; "
                "actual-data API tests require the local products."
            )
        settings = Settings(
            project_root=PROJECT_ROOT,
            data_dir=DATA_DIR,
            max_raster_pixels=100_000,
            cors_origins=(TEST_ORIGIN,),
        )
        cls.client_context = TestClient(create_app(settings))
        cls.client = cls.client_context.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "client_context", None) is not None:
            cls.client_context.__exit__(None, None, None)

    def test_health_cors_and_acquisition_contracts(self) -> None:
        health = self.client.get("/api/v1/health")
        self.assertEqual(health.status_code, 200, health.text)
        self.assertEqual(health.json()["status"], "ok")
        self.assertTrue(health.json()["data_directory_configured"])

        preflight = self.client.options(
            "/api/v1/health",
            headers={
                "Origin": TEST_ORIGIN,
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertEqual(preflight.status_code, 200)
        self.assertEqual(preflight.headers["access-control-allow-origin"], TEST_ORIGIN)

        acquisitions = self.client.get("/api/v1/acquisitions")
        self.assertEqual(acquisitions.status_code, 200, acquisitions.text)
        products = acquisitions.json()
        landsat = [
            item
            for item in products
            if "land_surface_temperature" in item["available_products"]
        ]
        self.assertEqual(
            {item["acquisition_date"] for item in landsat}, set(LANDSAT_DATES)
        )
        self.assertTrue(
            any(item["acquisition_date"] == "2025-05-07" for item in products)
        )

    def test_summary_ward_and_recommendation_routes_use_existing_products(self) -> None:
        summary = self.client.get("/api/v1/dashboard/summary")
        self.assertEqual(summary.status_code, 200, summary.text)
        self.assertEqual(summary.json()["total_wards"], 145)
        self.assertAlmostEqual(summary.json()["ward_boundary_coverage_percent"], 90.2192, delta=0.01)

        boundaries = self.client.get("/api/v1/wards/boundaries")
        self.assertEqual(boundaries.status_code, 200, boundaries.text)
        self.assertEqual(boundaries.json()["type"], "FeatureCollection")
        self.assertEqual(len(boundaries.json()["features"]), 145)

        ward_statistics = self.client.get("/api/v1/wards/statistics")
        self.assertEqual(ward_statistics.status_code, 200, ward_statistics.text)
        self.assertEqual(ward_statistics.json()["total_wards"], 145)
        ward_id = ward_statistics.json()["wards"][0]["ward_id"]

        ward_recommendations = self.client.get(
            "/api/v1/wards/recommendations", params={"ward_id": ward_id}
        )
        self.assertEqual(ward_recommendations.status_code, 200, ward_recommendations.text)
        self.assertEqual(ward_recommendations.json()["returned_wards"], 1)

        recommendations = self.client.get("/api/v1/cooling-recommendations")
        self.assertEqual(recommendations.status_code, 200, recommendations.text)
        self.assertEqual(recommendations.json()["type"], "FeatureCollection")
        self.assertGreater(len(recommendations.json()["features"]), 0)

    def test_scene_hotspot_and_scenario_routes_preserve_metadata(self) -> None:
        scene = self.client.get("/api/v1/hotspots/2025-04-14/info")
        self.assertEqual(scene.status_code, 200, scene.text)
        self.assertEqual(scene.json()["acquisition_date"], "2025-04-14")
        self.assertGreater(scene.json()["hotspot_area_km2"], 0)

        catalog = self.client.get("/api/v1/intervention-scenarios")
        self.assertEqual(catalog.status_code, 200, catalog.text)
        self.assertEqual(catalog.json()["scenario_count"], 15)
        self.assertFalse(catalog.json()["temperature_change_estimated"])
        self.assertFalse(catalog.json()["temperature_change_observed"])
        scenario_id = catalog.json()["scenarios"][0]["scenario_id"]
        scenario_map = self.client.get(
            f"/api/v1/intervention-scenarios/{scenario_id}/map"
        )
        self.assertEqual(scenario_map.status_code, 200, scenario_map.text)
        self.assertTrue(scenario_map.headers["content-type"].startswith("image/png"))

    def test_raster_routes_return_bounded_geotiffs_and_reject_invalid_bounds(self) -> None:
        date_text = LANDSAT_DATES[0]
        routes = (
            (f"/api/v1/heat-maps/{date_text}", {"col_off": 0, "row_off": 0, "width": 16, "height": 16}),
            (f"/api/v1/heat-maps/{date_text}", {"west": 78.44, "south": 17.39, "east": 78.46, "north": 17.41}),
            (f"/api/v1/hotspots/{date_text}", {"col_off": 0, "row_off": 0, "width": 16, "height": 16}),
            ("/api/v1/land-cover", {"col_off": 0, "row_off": 0, "width": 16, "height": 16}),
            ("/api/v1/heat-susceptibility/score", {"col_off": 0, "row_off": 0, "width": 16, "height": 16}),
        )
        for route, params in routes:
            with self.subTest(route=route, params=params):
                response = self.client.get(route, params=params)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.headers["content-type"], "image/tiff")
                self.assertEqual(response.headers["x-raster-crs"], "EPSG:32644")
                width = int(response.headers["x-raster-width"])
                height = int(response.headers["x-raster-height"])
                self.assertGreater(width, 0)
                self.assertGreater(height, 0)
                self.assertLessEqual(width * height, 100_000)
                self.assertTrue(response.content[:4] in (b"II*\x00", b"MM\x00*"))

        invalid = self.client.get(
            f"/api/v1/heat-maps/{date_text}",
            params={"west": 78.46, "south": 17.39, "east": 78.44, "north": 17.41},
        )
        self.assertEqual(invalid.status_code, 422, invalid.text)

    def test_full_raster_request_is_limited_and_optional_database_is_unavailable(self) -> None:
        full_raster = self.client.get(f"/api/v1/heat-maps/{LANDSAT_DATES[0]}")
        self.assertEqual(full_raster.status_code, 413, full_raster.text)

        database = self.client.get("/api/v1/db/wards")
        self.assertEqual(database.status_code, 503, database.text)
        self.assertEqual(database.json()["detail"], "Database access is not configured.")


if __name__ == "__main__":
    unittest.main()
