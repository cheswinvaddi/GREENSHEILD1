"""Focused tests for percentage-based cooling scenario construction."""

from __future__ import annotations

import unittest

import numpy as np

from scripts.analysis.cooling_simulation import (
    land_cover_composition,
    scenario_raster_bands,
    select_pixels,
    validate_percentages,
)


class CoolingSimulationTests(unittest.TestCase):
    def test_percentages_require_unique_finite_values_in_range(self) -> None:
        self.assertEqual(validate_percentages([5, 10.5, 100]), (5.0, 10.5, 100.0))
        for values in ([], [-1], [101], [5, 5], [float("nan")]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                validate_percentages(values)

    def test_selection_rounds_up_and_is_deterministic(self) -> None:
        eligible = np.array([[True, True, True, False]])
        score = np.array([[0.7, 0.9, 0.8, 1.0]])
        frequency = np.array([[2, 2, 3, 4]])
        priority = np.array([[3, 2, 2, 1]])
        tie_breaker = np.array([[0.5, 0.1, 0.9, 1.0]])

        selected = select_pixels(
            eligible,
            10,
            score,
            frequency,
            priority,
            tie_breaker,
        )
        repeated = select_pixels(
            eligible,
            10,
            score,
            frequency,
            priority,
            tie_breaker,
        )

        np.testing.assert_array_equal(selected, [[False, True, False, False]])
        np.testing.assert_array_equal(selected, repeated)
        self.assertEqual(int(selected.sum()), 1)

    def test_land_cover_conversion_and_overlay_preserve_nodata(self) -> None:
        baseline = np.array([[1, 1, 2], [3, 4, 0]], dtype=np.uint8)
        valid = np.array([[True, True, True], [True, True, False]])
        eligible = np.array([[True, True, False], [False, False, False]])
        selected = np.array([[True, False, False], [False, False, False]])

        converted, proposed = scenario_raster_bands(
            baseline,
            valid,
            eligible,
            selected,
            convert_to_vegetation=True,
        )
        overlay, overlay_proposed = scenario_raster_bands(
            baseline,
            valid,
            eligible,
            selected,
            convert_to_vegetation=False,
        )

        self.assertEqual(int(proposed[0, 0]), 2)
        self.assertEqual(int(proposed[0, 1]), 1)
        np.testing.assert_array_equal(overlay_proposed[valid], baseline[valid])
        self.assertTrue(np.all(converted[:, 1, 2] == 255))
        self.assertTrue(np.all(overlay[:, 1, 2] == 255))
        self.assertEqual(int(converted[3, 0, 0]), 1)
        self.assertEqual(int(converted[3, 0, 1]), 0)

    def test_land_cover_conversion_rejects_non_built_up_cells(self) -> None:
        baseline = np.array([[2]], dtype=np.uint8)
        valid = np.array([[True]])
        eligible = np.array([[True]])
        selected = np.array([[True]])
        with self.assertRaises(ValueError):
            scenario_raster_bands(
                baseline,
                valid,
                eligible,
                selected,
                convert_to_vegetation=True,
            )

    def test_composition_accounts_for_area_and_percent_changes(self) -> None:
        baseline = np.array([[1, 1, 2, 3]], dtype=np.uint8)
        proposed = np.array([[2, 1, 2, 3]], dtype=np.uint8)
        valid = np.ones((1, 4), dtype=bool)

        rows = land_cover_composition(baseline, proposed, valid, 0.0009)

        built = rows[0]
        vegetation = rows[1]
        self.assertAlmostEqual(built["area_change_km2"], -0.0009)
        self.assertAlmostEqual(vegetation["area_change_km2"], 0.0009)
        self.assertAlmostEqual(
            sum(row["area_change_km2"] for row in rows),
            0.0,
            places=10,
        )
        self.assertAlmostEqual(sum(row["baseline_percent_of_valid_area"] for row in rows), 100.0)


if __name__ == "__main__":
    unittest.main()
