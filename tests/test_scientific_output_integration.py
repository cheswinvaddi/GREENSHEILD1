from __future__ import annotations

import csv
import json
import unittest
from datetime import date
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.windows import Window
from shapely.geometry import shape

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
PROCESSED_DIR = DATA_DIR / "processed"
OBSERVATION_DATES = ("2025-04-14", "2025-04-22", "2025-04-30", "2025-05-08")


def load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as file:
        return json.load(file)


def raster_paths(directory: str, pattern: str) -> list[Path]:
    return sorted((PROCESSED_DIR / directory).glob(pattern))


def assert_same_grid(test: unittest.TestCase, paths: list[Path]) -> None:
    test.assertGreater(len(paths), 1)
    with rasterio.open(paths[0]) as reference:
        reference_grid = (
            reference.crs,
            reference.width,
            reference.height,
            reference.transform,
            reference.res,
        )
    for path in paths[1:]:
        with rasterio.open(path) as dataset:
            test.assertEqual(
                (
                    dataset.crs,
                    dataset.width,
                    dataset.height,
                    dataset.transform,
                    dataset.res,
                ),
                reference_grid,
                msg=f"Raster grid differs: {path.relative_to(PROJECT_ROOT)}",
            )


class ScientificOutputIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not raster_paths("landsat/lst", "*_LST_C.tif"):
            raise unittest.SkipTest(
                "Processed scientific rasters are intentionally untracked; "
                "this read-only suite requires the local data products."
            )

    def test_expected_products_exist_and_have_georeferencing(self) -> None:
        expected = {
            "Landsat LST": raster_paths("landsat/lst", "*_LST_C.tif"),
            "Landsat reflectance": raster_paths(
                "landsat/surface_reflectance", "*_surface_reflectance.tif"
            ),
            "Sentinel NDVI": raster_paths("sentinel/ndvi", "*_NDVI.tif"),
            "Sentinel NDBI": raster_paths("sentinel/ndbi", "*_NDBI.tif"),
            "Sentinel NDWI": raster_paths("sentinel/ndwi", "*_NDWI.tif"),
            "Heat intensity": raster_paths("urban_heat", "heat_intensity_*.tif"),
            "Heat hotspots": raster_paths("urban_heat", "hotspots_*.tif"),
            "LST anomalies": raster_paths("urban_heat", "lst_anomaly_*.tif"),
            "Hotspot persistence frequency": raster_paths(
                "urban_heat", "hotspot_persistence_frequency.tif"
            ),
            "Persistent hotspots": raster_paths(
                "urban_heat", "persistent_hotspots_3_of_4.tif"
            ),
            "Susceptibility": raster_paths("heat_susceptibility", "susceptibility_*.tif"),
            "Cooling priority": raster_paths(
                "cooling_recommendations", "intervention_priority.tif"
            ),
            "Intervention scenarios": raster_paths(
                "cooling_simulation/scenarios", "*.tif"
            ),
        }
        expected_counts = {
            "Landsat LST": 4,
            "Landsat reflectance": 4,
            "Sentinel NDVI": 1,
            "Sentinel NDBI": 1,
            "Sentinel NDWI": 1,
            "Heat intensity": 4,
            "Heat hotspots": 4,
            "LST anomalies": 4,
            "Hotspot persistence frequency": 1,
            "Persistent hotspots": 1,
            "Susceptibility": 3,
            "Cooling priority": 1,
            "Intervention scenarios": 15,
        }
        for product, paths in expected.items():
            with self.subTest(product=product):
                self.assertEqual(len(paths), expected_counts[product], paths)
                for path in paths:
                    with rasterio.open(path) as dataset:
                        self.assertIsNotNone(dataset.crs, path)
                        self.assertGreater(dataset.width, 0, path)
                        self.assertGreater(dataset.height, 0, path)
                        self.assertIsNotNone(dataset.nodata, path)
                        self.assertTrue(np.isfinite(dataset.res).all(), path)

    def test_invalid_source_coverage_remains_nodata(self) -> None:
        paths = [
            raster_paths("landsat/lst", "*_LST_C.tif")[0],
            raster_paths("sentinel/ndvi", "*_NDVI.tif")[0],
            PROCESSED_DIR / "land_cover/land_cover_2025-05-07.tif",
            PROCESSED_DIR / "heat_susceptibility/susceptibility_score.tif",
            PROCESSED_DIR
            / "cooling_simulation/scenarios/vegetation_increase_p10.tif",
        ]
        for path in paths:
            with self.subTest(product=path.relative_to(PROJECT_ROOT)):
                with rasterio.open(path) as dataset:
                    size = min(64, dataset.width, dataset.height)
                    windows = (
                        Window(0, 0, size, size),
                        Window(dataset.width - size, 0, size, size),
                        Window(0, dataset.height - size, size, size),
                        Window(dataset.width - size, dataset.height - size, size, size),
                        Window(
                            (dataset.width - size) // 2,
                            (dataset.height - size) // 2,
                            size,
                            size,
                        ),
                    )
                    masks = np.concatenate(
                        [dataset.read_masks(1, window=window).ravel() for window in windows]
                    )
                    self.assertTrue(np.any(masks == 0), "NoData gaps were not retained.")
                    self.assertTrue(np.any(masks > 0), "No valid source pixels were found.")

    def test_landsat_products_are_date_matched_and_aligned(self) -> None:
        lst_paths = raster_paths("landsat/lst", "*_LST_C.tif")
        reflectance_paths = raster_paths(
            "landsat/surface_reflectance", "*_surface_reflectance.tif"
        )
        self.assertEqual(
            {
                path.name.split("_")[3]
                for path in lst_paths
            },
            {item.replace("-", "") for item in OBSERVATION_DATES},
        )
        assert_same_grid(self, lst_paths + reflectance_paths)
        for path in lst_paths + reflectance_paths:
            with rasterio.open(path) as dataset:
                self.assertEqual(dataset.crs.to_epsg(), 32644)
                self.assertEqual(dataset.res, (30.0, 30.0))

    def test_heat_and_susceptibility_products_match_the_analysis_grid(self) -> None:
        lst_paths = raster_paths("landsat/lst", "*_LST_C.tif")
        heat_paths = (
            raster_paths("urban_heat", "heat_intensity_*.tif")
            + raster_paths("urban_heat", "hotspots_*.tif")
            + raster_paths("urban_heat", "lst_anomaly_*.tif")
            + raster_paths(
                "urban_heat", "hotspot_persistence_frequency.tif"
            )
            + raster_paths("urban_heat", "persistent_hotspots_3_of_4.tif")
            + raster_paths("heat_susceptibility", "susceptibility_*.tif")
            + raster_paths("cooling_simulation/scenarios", "*.tif")
        )
        assert_same_grid(self, lst_paths + heat_paths)
        summary = load_json(
            PROCESSED_DIR / "heat_susceptibility/susceptibility_summary.json"
        )
        grid = summary["analysis_grid"]
        with rasterio.open(
            PROCESSED_DIR / "heat_susceptibility/susceptibility_score.tif"
        ) as dataset:
            self.assertEqual(dataset.crs.to_string(), grid["crs"])
            self.assertEqual(dataset.width, grid["width"])
            self.assertEqual(dataset.height, grid["height"])
            self.assertEqual(list(dataset.transform)[:6], grid["transform"][:6])

    def test_sentinel_indices_and_land_cover_share_the_documented_grid(self) -> None:
        paths = (
            raster_paths("sentinel/ndvi", "*_NDVI.tif")
            + raster_paths("sentinel/ndbi", "*_NDBI.tif")
            + raster_paths("sentinel/ndwi", "*_NDWI.tif")
            + [
                PROCESSED_DIR / "land_cover/features_20m.tif",
                PROCESSED_DIR / "land_cover/land_cover_2025-05-07.tif",
                PROCESSED_DIR / "land_cover/worldcover_2021_labels_20m.tif",
                PROCESSED_DIR / "land_cover/spatial_split_20m.tif",
            ]
        )
        assert_same_grid(self, paths)
        metadata = load_json(PROCESSED_DIR / "land_cover/feature_metadata.json")
        self.assertEqual(metadata["sentinel_acquisition_date"], "2025-05-07")
        self.assertEqual(metadata["crs"], "EPSG:32644")
        self.assertEqual(metadata["resolution_m"], [20.0, 20.0])
        self.assertEqual(metadata["feature_names"][-3:], ["NDVI", "NDBI", "NDWI"])
        with rasterio.open(PROCESSED_DIR / "land_cover/features_20m.tif") as dataset:
            self.assertEqual(dataset.count, len(metadata["feature_names"]))
            self.assertEqual((dataset.width, dataset.height), tuple(metadata["dimensions"]))

    def test_manifest_lineage_and_landsat_observation_window(self) -> None:
        manifest = load_json(PROCESSED_DIR / "ghmc/clipped/manifest.json")
        self.assertEqual(manifest["crs"], "EPSG:32644")
        self.assertIn("no temporal compositing", manifest["date_policy"])
        for relative_path in manifest["outputs"]:
            product = (PROJECT_ROOT / relative_path).resolve()
            self.assertTrue(product.is_relative_to(PROJECT_ROOT))
            self.assertTrue(product.is_file(), relative_path)

        heat = load_json(PROCESSED_DIR / "urban_heat/scene_statistics.json")
        dates = [scene["date"] for scene in heat["scenes"]]
        self.assertEqual(tuple(dates), OBSERVATION_DATES)
        self.assertEqual(
            (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[0])).days,
            24,
        )
        for scene in heat["scenes"]:
            for key in ("lst_source", "reflectance_source"):
                self.assertTrue((PROJECT_ROOT / scene[key]).is_file(), scene[key])
            for key in ("anomaly", "intensity", "hotspot"):
                self.assertTrue((PROJECT_ROOT / scene["outputs"][key]).is_file())

        susceptibility = load_json(
            PROCESSED_DIR / "heat_susceptibility/susceptibility_summary.json"
        )
        self.assertFalse(susceptibility["ground_truth_validation"])
        self.assertEqual(
            susceptibility["component_statistics"]["lst_percentile"][
                "acquisition_dates"
            ],
            list(OBSERVATION_DATES),
        )
        for component in ("low_ndvi", "ndbi", "low_ndwi", "land_cover"):
            source = susceptibility["component_statistics"][component]["path"]
            self.assertTrue((PROJECT_ROOT / source).is_file(), source)

    def test_scenario_inventory_and_scientific_flags(self) -> None:
        summary = load_json(
            PROCESSED_DIR / "cooling_simulation/scenario_summary.json"
        )
        self.assertFalse(summary["temperature_change_estimated"])
        self.assertFalse(summary["temperature_change_observed"])
        with (PROCESSED_DIR / "cooling_simulation/scenario_comparison.csv").open(
            newline="", encoding="utf-8"
        ) as file:
            scenarios = list(csv.DictReader(file))
        self.assertEqual(len(scenarios), 15)
        self.assertEqual(
            {
                float(row["requested_percent_of_eligible"])
                for row in scenarios
            },
            {5.0, 10.0, 20.0},
        )
        for row in scenarios:
            self.assertEqual(row["temperature_change_estimated"].lower(), "false")
            self.assertTrue(
                (
                    PROCESSED_DIR
                    / "cooling_simulation/scenarios"
                    / f"{row['scenario_id']}.tif"
                ).is_file()
            )
            self.assertTrue(
                (
                    PROCESSED_DIR
                    / "cooling_simulation/maps"
                    / f"{row['scenario_id']}.png"
                ).is_file()
            )

    def test_recommendations_and_classification_limitations_are_preserved(self) -> None:
        with (
            PROCESSED_DIR
            / "cooling_recommendations/cooling_recommendations.geojson"
        ).open(encoding="utf-8") as file:
            collection = json.load(file)
        self.assertEqual(collection["type"], "FeatureCollection")
        self.assertGreater(len(collection["features"]), 0)
        for feature in collection["features"]:
            self.assertTrue(shape(feature["geometry"]).is_valid)
            properties = feature["properties"]
            self.assertNotIn("confirmed_available", properties)

        evaluation = load_json(PROCESSED_DIR / "land_cover/evaluation_metrics.json")
        self.assertEqual(evaluation["reference_dataset"], "ESA WorldCover 10 m 2021 v200")
        self.assertEqual(evaluation["temporal_offset_years"], 4)
        metrics = evaluation["class_metrics"]
        self.assertLess(metrics["Bare land"]["precision"], 0.1)
        self.assertLess(metrics["Agricultural land"]["precision"], 0.3)
        self.assertIn("not independently surveyed", evaluation["interpretation"])

    def test_ward_boundaries_are_valid_and_cover_only_part_of_ghmc(self) -> None:
        wards = gpd.read_file(DATA_DIR / "raw/boundaries/ghmc-wards.geojson")
        ghmc = gpd.read_file(DATA_DIR / "raw/boundaries/ghmc-area.geojson")
        self.assertEqual(wards.crs.to_epsg(), 4326)
        self.assertEqual(ghmc.crs.to_epsg(), 4326)
        self.assertEqual(len(wards), 145)
        self.assertTrue(wards.geometry.is_valid.all())
        self.assertTrue(ghmc.geometry.is_valid.all())
        self.assertFalse(ghmc.geometry.is_empty.any())

        projected_wards = wards.to_crs("EPSG:32644")
        projected_ghmc = ghmc.to_crs("EPSG:32644")
        covered_area = projected_wards.geometry.union_all().area
        ghmc_area = projected_ghmc.geometry.union_all().area
        coverage_percent = covered_area / ghmc_area * 100
        self.assertAlmostEqual(coverage_percent, 90.2192, delta=0.01)
        self.assertGreater(ghmc_area - covered_area, 0)


if __name__ == "__main__":
    unittest.main()
