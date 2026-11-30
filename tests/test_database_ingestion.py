from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from backend.app.db.ingestion import (
    IngestionError,
    _as_multipolygon,
    _number,
    _recommendation_rows,
    _read_wards,
    _scenario_rows,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class DatabaseIngestionTests(unittest.TestCase):
    def test_geometry_validation_normalizes_and_repairs_polygonal_shapes(self) -> None:
        polygon = {
            "type": "Polygon",
            "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
        }
        geometry, repaired = _as_multipolygon(polygon)
        self.assertEqual(geometry.geom_type, "MultiPolygon")
        self.assertTrue(geometry.is_valid)
        self.assertFalse(repaired)

        bow_tie = {
            "type": "Polygon",
            "coordinates": [[[0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]],
        }
        fixed, repaired = _as_multipolygon(bow_tie)
        self.assertEqual(fixed.geom_type, "MultiPolygon")
        self.assertTrue(fixed.is_valid)
        self.assertTrue(repaired)

    def test_non_polygonal_and_empty_geometries_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            _as_multipolygon({"type": "Point", "coordinates": [0, 0]})
        with self.assertRaises(ValueError):
            _as_multipolygon({"type": "Polygon", "coordinates": []})

    def test_empty_source_numbers_remain_null_and_non_finite_values_fail(self) -> None:
        self.assertIsNone(_number(None, "value"))
        self.assertIsNone(_number("", "value"))
        self.assertEqual(_number("1.25", "value"), 1.25)
        with self.assertRaises(IngestionError):
            _number("NaN", "value")

    def test_missing_ward_geometry_is_skipped_and_counted(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            data_dir = Path(temporary)
            boundary_path = data_dir / "raw/boundaries/ghmc-wards.geojson"
            boundary_path.parent.mkdir(parents=True)
            boundary_path.write_text(
                json.dumps(
                    {
                        "type": "FeatureCollection",
                        "features": [
                            {
                                "type": "Feature",
                                "geometry": None,
                                "properties": {"@id": "ward/source-1", "name": "Source ward"},
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            records, projected, counts = _read_wards(data_dir)
        self.assertEqual(records, [])
        self.assertEqual(projected, {})
        self.assertEqual(counts["ward_missing_geometry"], 1)

    def test_recommendation_null_estimates_and_scenario_temperature_flags(self) -> None:
        data_dir = PROJECT_ROOT / "data"
        recommendations, counts = _recommendation_rows(
            data_dir,
            {"relation/7848799"},
        )
        self.assertEqual(len(recommendations), 696)
        self.assertGreater(counts["recommendation_unmatched_ward"], 0)
        self.assertTrue(
            any(
                record["supporting_indicators"].get("estimated_intervention_area_km2")
                is None
                for record in recommendations
            )
        )
        scenarios = _scenario_rows(data_dir)
        self.assertEqual(len(scenarios), 15)
        self.assertTrue(all(not row["temperature_change_estimated"] for row in scenarios))


if __name__ == "__main__":
    unittest.main()
